"""Embedded remote session collector and transcript extraction scripts."""

from __future__ import annotations

# Shared Python snippet embedded in remote scripts for read-only SQLite access.
REMOTE_READONLY_SQLITE_HELPER = r'''
def open_readonly_sqlite(db_path, timeout=2.0):
    from pathlib import Path
    uri = Path(db_path).expanduser().resolve().as_uri() + '?mode=ro'
    return sqlite3.connect(uri, uri=True, timeout=timeout)
'''

# --------------------------------------------------------------------------
# Remote collector script (POSIX Python)
# --------------------------------------------------------------------------

COLLECTOR_SCRIPT_PY = (
    r'''
import os, json, glob, sqlite3, sys, re
try:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass
'''
    + REMOTE_READONLY_SQLITE_HELPER
    + r'''
def extract_git_repo_name(url):
    if not url: return ''
    m = re.search(r'[:/]([^/:]+?)(?:\.git)?$', str(url).strip())
    if m:
        name = m.group(1).strip()
        if name and name not in ('.', '..', '/'):
            return name
    return ''

def get_git_repo_name_from_dir(d):
    if not d or not os.path.isdir(d): return ''
    cfg = os.path.join(d, '.git', 'config')
    if os.path.isfile(cfg):
        try:
            with open(cfg, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read()
                m = re.search(r'url\s*=\s*.*[:/]([^/:]+?)(?:\.git)?$', content, re.M)
                if m:
                    name = m.group(1).strip()
                    if name and name not in ('.', '..', '/'):
                        return name
        except Exception: pass
    return ''

def is_generic_name(name):
    if not name: return True
    n = str(name).strip().lower()
    return n in ('workspace', 'codex-workspace', 'codebuddy-workspace', 'default', 'projects', 'scratch')

def is_generic_path(p):
    if not p: return True
    norm = os.path.normpath(str(p)).rstrip('/\\')
    base = os.path.basename(norm).lower()
    if base in ('workspace', 'projects', 'scratch', 'documents', 'desktop', 'downloads', 'home', ''):
        return True
    parts = [x for x in norm.split(os.sep) if x]
    if len(parts) <= 2:
        return True
    return False

def extract_project_from_slug(slug):
    if not slug: return ''
    clean = str(slug).strip('-')
    patterns = [
        r'^(?:Users|home)-[^-]+-workspace-(?:projects|scratch|references)-',
        r'^(?:Users|home)-[^-]+-(?:projects|scratch|references)-',
        r'^(?:Users|home)-[^-]+-workspace-',
        r'^(?:Users|home)-[^-]+-',
        r'^(?:workspace|repos|repositories)-(?:projects|scratch|references)-',
        r'^(?:workspace|repos|repositories)-',
        r'^(?:projects|scratch|references)-',
    ]
    candidate = clean
    for pat in patterns:
        m = re.sub(pat, '', candidate)
        if m and m != candidate:
            candidate = m
            break
    candidate = re.sub(r'^(?:projects|scratch|references)-', '', candidate)
    return candidate or clean

def detect_codex_project_from_rollout(file_p, base_cwd):
    if not file_p: return '', ''
    target = file_p
    if not os.path.isfile(target):
        if os.path.isfile(target + '.zst'):
            target = target + '.zst'
    if not os.path.isfile(target):
        return '', ''

    lines = []
    if target.endswith('.zst'):
        try:
            import subprocess
            proc = subprocess.Popen(['zstd', '-dc', target], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            try:
                for _ in range(80):
                    l = proc.stdout.readline().decode('utf-8', 'ignore')
                    if not l: break
                    lines.append(l)
            finally:
                try:
                    if proc.stdout: proc.stdout.close()
                except Exception: pass
                try:
                    proc.terminate()
                except Exception: pass
                try:
                    proc.wait(timeout=2)
                except Exception:
                    try: proc.kill()
                    except Exception: pass
        except Exception: pass
    else:
        try:
            with open(target, 'r', encoding='utf-8', errors='ignore') as rf:
                for _ in range(80):
                    l = rf.readline()
                    if not l: break
                    lines.append(l)
        except Exception: pass

    for l in lines:
        try:
            rm = json.loads(l)
            pld = rm.get('payload', {}) if isinstance(rm.get('payload'), dict) else rm
            rgit = pld.get('gitOriginUrl') or pld.get('git_origin_url') or rm.get('gitOriginUrl') or rm.get('git_origin_url')
            if rgit:
                g = extract_git_repo_name(rgit)
                if g and not is_generic_name(g):
                    return g, (base_cwd or '')
            rcwd = pld.get('cwd') or pld.get('workingDirectory') or rm.get('cwd')
            if rcwd and not is_generic_path(rcwd):
                g = extract_git_repo_name(get_git_repo_name_from_dir(rcwd)) or os.path.basename(os.path.normpath(rcwd))
                if g and not is_generic_name(g):
                    return g, rcwd
            if isinstance(pld, dict) and pld.get('cwd') and not is_generic_path(pld.get('cwd')):
                tc_cwd = pld.get('cwd')
                g = extract_git_repo_name(get_git_repo_name_from_dir(tc_cwd)) or os.path.basename(os.path.normpath(tc_cwd))
                if g and not is_generic_name(g):
                    return g, tc_cwd
            text_to_search = ''
            if pld.get('type') in ('function_call', 'custom_tool_call'):
                text_to_search += str(pld.get('arguments') or '') + ' ' + str(pld.get('input') or '')
            m_paths = re.findall(r'(?:Add File|Update File|\*\*\* File|workdir[\"\']?\s*:\s*[\"\'])\s*:?\s*([^\s,\"\']+)', text_to_search)
            for cand_path in m_paths:
                if not is_generic_path(cand_path):
                    cand_dir = cand_path if os.path.isdir(cand_path) else os.path.dirname(cand_path)
                    while cand_dir and not is_generic_path(cand_dir):
                        g = extract_git_repo_name(get_git_repo_name_from_dir(cand_dir))
                        if g: return g, cand_dir
                        base_b = os.path.basename(os.path.normpath(cand_dir))
                        if not is_generic_name(base_b):
                            return base_b, cand_dir
                        cand_dir = os.path.dirname(cand_dir)

            m_cmds = re.findall(r'(?:mkdir\s+(?:-p\s+)?|cd\s+[\'\"`]?)([\w\-\.]+)', text_to_search)
            for sub in m_cmds:
                if not is_generic_name(sub) and not sub.startswith('-'):
                    sub_full = os.path.join(base_cwd, sub) if base_cwd else sub
                    g = extract_git_repo_name(get_git_repo_name_from_dir(sub_full))
                    return g or sub, (sub_full if os.path.exists(sub_full) else (base_cwd or ''))

            m_ws = re.findall(r'/(?:workspace|projects|scratch)/([\w\-\.]+)', text_to_search)
            for sub in m_ws:
                if not is_generic_name(sub) and not sub.startswith('-'):
                    sub_full = os.path.join(base_cwd, sub) if base_cwd else sub
                    g = extract_git_repo_name(get_git_repo_name_from_dir(sub_full))
                    return g or sub, (sub_full if os.path.exists(sub_full) else (base_cwd or ''))
        except Exception: pass

    return '', ''

def resolve_slug(slug):
    parts = [p for p in slug.split('-') if p]
    cur = '/'
    i = 0
    while i < len(parts):
        matched = False
        for j in range(len(parts), i, -1):
            candidate = '-'.join(parts[i:j])
            test_path = os.path.join(cur, candidate)
            if os.path.exists(test_path):
                cur = test_path
                i = j
                matched = True
                break
        if not matched:
            cur = os.path.join(cur, parts[i])
            i += 1
    return cur

def collect_all():
    home = os.path.expanduser('~')
    sessions = []

    # 1. Claude Code
    claude_hist = os.path.join(home, '.claude', 'history.jsonl')
    claude_sessions = {}
    if os.path.isfile(claude_hist):
        try:
            with open(claude_hist, 'r', encoding='utf-8', errors='ignore') as f:
                for line in f:
                    line = line.strip()
                    if not line: continue
                    try:
                        obj = json.loads(line)
                        sid = obj.get('sessionId')
                        if not sid: continue
                        if sid not in claude_sessions:
                            proj = obj.get('project') or ''
                            proj_name = extract_git_repo_name(get_git_repo_name_from_dir(proj)) or (os.path.basename(proj) if proj else 'default')
                            claude_sessions[sid] = {
                                'session_key': sid,
                                'agent_id': 'claude',
                                'title': (obj.get('display') or '')[:150],
                                'project_path': proj,
                                'project_name': proj_name,
                                'file_path': '',
                                'updated_at': obj.get('timestamp'),
                                'message_count': 0
                            }
                        claude_sessions[sid]['message_count'] += 1
                        ts = obj.get('timestamp')
                        if ts and ts > (claude_sessions[sid]['updated_at'] or 0):
                            claude_sessions[sid]['updated_at'] = ts
                    except Exception: pass
        except Exception: pass

    # Scan Claude project files
    projects_dir = os.path.join(home, '.claude', 'projects')
    if os.path.isdir(projects_dir):
        try:
            for p in glob.glob(os.path.join(projects_dir, '*', '*.jsonl')):
                base = os.path.basename(p)
                sid = base[:-6] if base.endswith('.jsonl') else base
                parent_dir = os.path.dirname(p)
                folder_slug = os.path.basename(parent_dir)
                rec_path = resolve_slug(folder_slug)
                proj_name = extract_git_repo_name(get_git_repo_name_from_dir(rec_path)) or (os.path.basename(rec_path) if rec_path else 'default')

                if sid in claude_sessions:
                    claude_sessions[sid]['file_path'] = p
                    if claude_sessions[sid]['project_name'] == 'default' and proj_name != 'default':
                        claude_sessions[sid]['project_name'] = proj_name
                        claude_sessions[sid]['project_path'] = rec_path
                else:
                    title = f"Claude Session {sid[:8]}"
                    ts = os.path.getmtime(p)
                    msg_cnt = 0
                    try:
                        with open(p, 'r', encoding='utf-8', errors='ignore') as pf:
                            for l in pf:
                                msg_cnt += 1
                                if msg_cnt == 1:
                                    try:
                                        first_obj = json.loads(l)
                                        if first_obj.get('type') == 'user':
                                            m = first_obj.get('message') or {}
                                            c = m.get('content') or first_obj.get('content') or ''
                                            if isinstance(c, str) and c:
                                                title = c[:150]
                                            elif isinstance(c, list) and c:
                                                for cb in c:
                                                    if isinstance(cb, dict) and cb.get('text'):
                                                        title = cb['text'][:150]
                                                        break
                                        if first_obj.get('timestamp'):
                                            ts = first_obj.get('timestamp')
                                    except Exception: pass
                    except Exception: pass
                    claude_sessions[sid] = {
                        'session_key': sid,
                        'agent_id': 'claude',
                        'title': title,
                        'project_path': rec_path,
                        'project_name': proj_name,
                        'file_path': p,
                        'updated_at': ts,
                        'message_count': msg_cnt or 1
                    }
        except Exception: pass
    sessions.extend(claude_sessions.values())

    # 2. Codex CLI (Extract from state_*.sqlite, session_index.jsonl, and history.jsonl)
    codex_sessions = {}

    # 2.1 First: Query state_*.sqlite which contains full cwd, git_origin_url, rollout_path, and project tables
    sqlite_dbs = sorted(glob.glob(os.path.join(home, '.codex', 'state_*.sqlite')), reverse=True)
    if sqlite_dbs:
        try:
            conn = open_readonly_sqlite(sqlite_dbs[0], timeout=2.0)
            try:
                cur = conn.cursor()
                cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='projects'")
                has_projects = bool(cur.fetchone())

                if has_projects:
                    project_map = {}
                    try:
                        cur.execute("SELECT p.id, p.name, pr.path FROM projects p LEFT JOIN project_roots pr ON p.id = pr.project_id")
                        for pid, pname, prpath in cur.fetchall():
                            if pid not in project_map:
                                project_map[pid] = {'name': pname or '', 'paths': []}
                            if prpath and prpath not in project_map[pid]['paths']:
                                project_map[pid]['paths'].append(prpath)
                    except Exception: pass

                    cur.execute("""
                        SELECT t.id, t.cwd, t.title, t.rollout_path, t.git_origin_url, t.updated_at, t.updated_at_ms, t.first_user_message, t.is_pinned, t.project_id
                        FROM threads t
                    """)
                    for row in cur.fetchall():
                        sid, cwd, title, rollout_path, git_url, updated_at, updated_at_ms, first_msg, is_pinned, project_id = row
                        if not sid: continue

                        proj_name = extract_git_repo_name(git_url)
                        effective_path = cwd or ''
                        if not proj_name and project_id in project_map:
                            p_info = project_map[project_id]
                            if p_info['name'] and not is_generic_name(p_info['name']):
                                proj_name = p_info['name']
                            if not proj_name and p_info['paths']:
                                for pr_path in p_info['paths']:
                                    n = extract_git_repo_name(get_git_repo_name_from_dir(pr_path)) or os.path.basename(os.path.normpath(pr_path))
                                    if n and not is_generic_name(n):
                                        proj_name = n
                                        effective_path = pr_path
                                        break
                        if not proj_name and cwd:
                            proj_name = extract_git_repo_name(get_git_repo_name_from_dir(cwd))
                            if not proj_name and not is_generic_path(cwd):
                                proj_name = os.path.basename(os.path.normpath(cwd))

                        file_p = rollout_path or ''
                        if file_p and not os.path.isfile(file_p) and os.path.isfile(file_p + '.zst'):
                            file_p = file_p + '.zst'

                        if is_generic_name(proj_name) or is_generic_path(effective_path):
                            d_name, d_path = detect_codex_project_from_rollout(file_p, effective_path)
                            if d_name and not is_generic_name(d_name):
                                proj_name = d_name
                            if d_path and not is_generic_path(d_path):
                                effective_path = d_path

                        if not proj_name or is_generic_name(proj_name):
                            if effective_path and not is_generic_path(effective_path):
                                proj_name = os.path.basename(os.path.normpath(effective_path))
                            else:
                                proj_name = 'workspace'

                        ts = updated_at_ms if updated_at_ms else updated_at
                        codex_sessions[sid] = {
                            'session_key': sid,
                            'agent_id': 'codex',
                            'title': (title or first_msg or f"Codex Thread {sid[:8]}")[:150],
                            'project_path': effective_path,
                            'project_name': proj_name,
                            'file_path': file_p,
                            'updated_at': ts,
                            'message_count': 1,
                            'is_pinned': bool(is_pinned) if is_pinned is not None else False
                        }
                else:
                    cur.execute("""
                        SELECT id, cwd, title, rollout_path, git_origin_url, updated_at, updated_at_ms, first_user_message, is_pinned
                        FROM threads
                    """)
                    for row in cur.fetchall():
                        sid, cwd, title, rollout_path, git_url, updated_at, updated_at_ms, first_msg, is_pinned = row
                        if not sid: continue

                        proj_name = extract_git_repo_name(git_url)
                        effective_path = cwd or ''
                        if not proj_name and cwd:
                            proj_name = extract_git_repo_name(get_git_repo_name_from_dir(cwd))
                            if not proj_name and not is_generic_path(cwd):
                                proj_name = os.path.basename(os.path.normpath(cwd))

                        file_p = rollout_path or ''
                        if file_p and not os.path.isfile(file_p) and os.path.isfile(file_p + '.zst'):
                            file_p = file_p + '.zst'

                        if is_generic_name(proj_name) or is_generic_path(effective_path):
                            d_name, d_path = detect_codex_project_from_rollout(file_p, effective_path)
                            if d_name and not is_generic_name(d_name):
                                proj_name = d_name
                            if d_path and not is_generic_path(d_path):
                                effective_path = d_path

                        if not proj_name or is_generic_name(proj_name):
                            if effective_path and not is_generic_path(effective_path):
                                proj_name = os.path.basename(os.path.normpath(effective_path))
                            else:
                                proj_name = 'workspace'

                        ts = updated_at_ms if updated_at_ms else updated_at
                        codex_sessions[sid] = {
                            'session_key': sid,
                            'agent_id': 'codex',
                            'title': (title or first_msg or f"Codex Thread {sid[:8]}")[:150],
                            'project_path': effective_path,
                            'project_name': proj_name,
                            'file_path': file_p,
                            'updated_at': ts,
                            'message_count': 1,
                            'is_pinned': bool(is_pinned) if is_pinned is not None else False
                        }
            finally:
                conn.close()
        except Exception: pass

    # 2.2 Supplement from session_index.jsonl (if sqlite missed any)
    codex_idx = os.path.join(home, '.codex', 'session_index.jsonl')
    if os.path.isfile(codex_idx):
        try:
            with open(codex_idx, 'r', encoding='utf-8', errors='ignore') as f:
                for line in f:
                    line = line.strip()
                    if not line: continue
                    try:
                        item = json.loads(line)
                        sid = item.get('id')
                        if sid:
                            if sid not in codex_sessions:
                                codex_sessions[sid] = {
                                    'session_key': sid,
                                    'agent_id': 'codex',
                                    'title': (item.get('thread_name') or '')[:150],
                                    'project_path': '',
                                    'project_name': 'workspace',
                                    'file_path': '',
                                    'updated_at': item.get('updated_at'),
                                    'message_count': 1
                                }
                            elif item.get('thread_name') and not codex_sessions[sid].get('title'):
                                codex_sessions[sid]['title'] = item['thread_name'][:150]
                    except Exception: pass
        except Exception: pass

    # 2.3 Supplement message count from history.jsonl
    codex_hist = os.path.join(home, '.codex', 'history.jsonl')
    if os.path.isfile(codex_hist):
        try:
            with open(codex_hist, 'r', encoding='utf-8', errors='ignore') as f:
                for line in f:
                    line = line.strip()
                    if not line: continue
                    try:
                        item = json.loads(line)
                        sid = item.get('session_id')
                        if sid and sid in codex_sessions:
                            codex_sessions[sid]['message_count'] += 1
                    except Exception: pass
        except Exception: pass

    # 2.4 Locate rollout file and derive project if missing or generic
    for sid, sinfo in codex_sessions.items():
        if not sinfo['file_path'] or not os.path.isfile(sinfo['file_path']):
            candidates = glob.glob(os.path.join(home, '.codex', 'sessions', '**', f'*{sid}*'), recursive=True)
            if not candidates:
                candidates = glob.glob(os.path.join(home, '.codex', 'archived_sessions', f'*{sid}*'))
            if candidates:
                sinfo['file_path'] = candidates[0]

        if is_generic_name(sinfo['project_name']) or is_generic_path(sinfo['project_path']):
            file_p = sinfo.get('file_path')
            if file_p and os.path.isfile(file_p):
                d_name, d_path = detect_codex_project_from_rollout(file_p, sinfo.get('project_path') or '')
                if d_name and not is_generic_name(d_name):
                    sinfo['project_name'] = d_name
                if d_path and not is_generic_path(d_path):
                    sinfo['project_path'] = d_path

        if sinfo['project_name'] in ('codex-workspace', 'default', '') or is_generic_name(sinfo['project_name']):
            if sinfo['project_path'] and not is_generic_path(sinfo['project_path']):
                sinfo['project_name'] = os.path.basename(os.path.normpath(sinfo['project_path']))
            else:
                sinfo['project_name'] = 'workspace'

    sessions.extend(codex_sessions.values())

    # 3. Antigravity (AGY)
    agy_hist = os.path.join(home, '.gemini', 'antigravity-cli', 'history.jsonl')
    agy_sessions = {}
    if os.path.isfile(agy_hist):
        try:
            with open(agy_hist, 'r', encoding='utf-8', errors='ignore') as f:
                for line in f:
                    line = line.strip()
                    if not line: continue
                    try:
                        item = json.loads(line)
                        cid = item.get('conversationId')
                        if cid:
                            if cid not in agy_sessions:
                                ws = item.get('workspace') or ''
                                brain_log = os.path.join(home, '.gemini', 'antigravity-cli', 'brain', cid, '.system_generated', 'logs', 'transcript.jsonl')
                                proj_name = get_git_repo_name_from_dir(ws) or (os.path.basename(ws) if ws else 'workspace')
                                agy_sessions[cid] = {
                                    'session_key': cid,
                                    'agent_id': 'agy',
                                    'title': (item.get('display') or '')[:150],
                                    'project_path': ws,
                                    'project_name': proj_name,
                                    'file_path': brain_log if os.path.isfile(brain_log) else '',
                                    'updated_at': item.get('timestamp'),
                                    'message_count': 0
                                }
                            agy_sessions[cid]['message_count'] += 1
                            ts = item.get('timestamp')
                            if ts and ts > (agy_sessions[cid]['updated_at'] or 0):
                                agy_sessions[cid]['updated_at'] = ts
                    except Exception: pass
        except Exception: pass
    sessions.extend(agy_sessions.values())

    # 4. OpenCode (SQLite: ~/.local/share/opencode/opencode.db)
    opencode_db = os.path.join(home, '.local', 'share', 'opencode', 'opencode.db')
    if os.path.isfile(opencode_db):
        try:
            conn = open_readonly_sqlite(opencode_db, timeout=2.0)
            try:
                cur = conn.cursor()
                cur.execute("""
                    SELECT s.id, s.title, s.directory, s.time_updated, s.tokens_input + s.tokens_output, count(m.id), p.name, p.worktree
                    FROM session s
                    LEFT JOIN message m ON s.id=m.session_id
                    LEFT JOIN project p ON s.project_id=p.id
                    GROUP BY s.id
                    ORDER BY s.time_updated DESC
                    LIMIT 150
                """)
                for row in cur.fetchall():
                    sid, title, directory, time_updated, tokens, msg_cnt, p_name, p_worktree = row
                    effective_dir = directory or p_worktree or ''
                    pname = extract_git_repo_name(get_git_repo_name_from_dir(effective_dir))
                    if not pname and p_name and not is_generic_name(p_name):
                        pname = p_name
                    if not pname and p_worktree and not is_generic_path(p_worktree):
                        pname = extract_git_repo_name(get_git_repo_name_from_dir(p_worktree)) or os.path.basename(os.path.normpath(p_worktree))
                    if not pname and effective_dir and not is_generic_path(effective_dir):
                        pname = os.path.basename(os.path.normpath(effective_dir))
                    if not pname or is_generic_name(pname):
                        pname = 'workspace'

                    sessions.append({
                        'session_key': sid,
                        'agent_id': 'opencode',
                        'title': (title or f"OpenCode Session {sid[:8]}")[:150],
                        'project_path': effective_dir,
                        'project_name': pname,
                        'file_path': opencode_db,
                        'updated_at': time_updated,
                        'message_count': max(1, msg_cnt or 1),
                        'token_count': tokens or 0
                    })
            finally:
                conn.close()
        except Exception: pass

    # 5. Pi coding agent (~/.pi/agent/sessions/<project_dir>/*.jsonl)
    pi_sessions_dir = os.path.join(home, '.pi', 'agent', 'sessions')
    if os.path.isdir(pi_sessions_dir):
        try:
            for p in sorted(glob.glob(os.path.join(pi_sessions_dir, '*', '*.jsonl')), key=os.path.getmtime, reverse=True)[:150]:
                folder_name = os.path.basename(os.path.dirname(p))
                fname = os.path.basename(p)
                sid = fname[:-6]
                if '_' in sid:
                    sid = sid.split('_', 1)[1]
                mtime = int(os.path.getmtime(p) * 1000)

                clean_folder = folder_name.strip('-')
                proj_path = '/' + clean_folder.replace('-', '/')
                proj_name = extract_git_repo_name(get_git_repo_name_from_dir(proj_path))
                if not proj_name or is_generic_name(proj_name):
                    proj_name = extract_project_from_slug(folder_name)
                if not proj_name or is_generic_name(proj_name):
                    proj_name = 'workspace'

                title = ''
                count = 0
                try:
                    with open(p, 'r', encoding='utf-8', errors='ignore') as fp:
                        for line in fp:
                            line = line.strip()
                            if not line: continue
                            count += 1
                            if not title:
                                try:
                                    obj = json.loads(line)
                                    msg = obj.get('message') or {}
                                    c = msg.get('content')
                                    if isinstance(c, list):
                                        for b in c:
                                            if isinstance(b, dict) and b.get('type') == 'text':
                                                title = b.get('text', '')[:150]
                                                break
                                    elif isinstance(c, str):
                                        title = c[:150]
                                except Exception: pass
                except Exception: pass

                sessions.append({
                    'session_key': sid,
                    'agent_id': 'pi',
                    'title': title or f"Pi Session {sid[:8]}",
                    'project_path': proj_path,
                    'project_name': proj_name,
                    'file_path': p,
                    'updated_at': mtime,
                    'message_count': count or 1
                })
        except Exception: pass

    # 6. Hermes Agent (SQLite: ~/.hermes/state.db)
    hermes_db = os.path.join(home, '.hermes', 'state.db')
    if os.path.isfile(hermes_db):
        try:
            conn = open_readonly_sqlite(hermes_db, timeout=2.0)
            try:
                cur = conn.cursor()
                cur.execute("""
                    SELECT id, title, cwd, git_repo_root, last_activity_at, started_at, message_count, pinned, session_key
                    FROM sessions
                    ORDER BY coalesce(last_activity_at, started_at) DESC
                    LIMIT 300
                """)
                for row in cur.fetchall():
                    sid, title, cwd, git_root, last_act, started_at, msg_count, pinned, skey = row
                    skey = skey or sid
                    if not skey: continue

                    proj_path = cwd or git_root or ''
                    proj_name = ''
                    if git_root:
                        proj_name = extract_git_repo_name(get_git_repo_name_from_dir(git_root))
                    if not proj_name and cwd:
                        proj_name = extract_git_repo_name(get_git_repo_name_from_dir(cwd)) or os.path.basename(os.path.normpath(cwd))
                    if not proj_name:
                        proj_name = 'hermes-workspace'

                    ts = last_act or started_at

                    sessions.append({
                        'session_key': skey,
                        'agent_id': 'hermes',
                        'title': (title or f"Hermes Session {skey[:8]}")[:150],
                        'project_path': proj_path,
                        'project_name': proj_name,
                        'file_path': hermes_db,
                        'updated_at': ts,
                        'message_count': msg_count or 1,
                        'is_pinned': bool(pinned) if pinned else False
                    })
            finally:
                conn.close()
        except Exception: pass

    # 7. CodeBuddy (Extract cwd from session jsonl and deduce from project slug)
    cb_dir = os.path.join(home, '.codebuddy', 'projects')
    if os.path.isdir(cb_dir):
        try:
            cb_files = sorted(glob.glob(os.path.join(cb_dir, '*', '*.jsonl')), key=os.path.getmtime, reverse=True)[:150]
            for p in cb_files:
                sid = os.path.basename(p)[:-6]
                mtime = int(os.path.getmtime(p) * 1000)
                folder_name = os.path.basename(os.path.dirname(p))
                title = ''
                cwd = ''
                count = 0
                first_real_prompt = ''
                first_command = ''
                try:
                    with open(p, 'r', encoding='utf-8', errors='ignore') as fp:
                        for line_idx, line in enumerate(fp):
                            line = line.strip()
                            if not line: continue
                            count += 1
                            if line_idx < 30:
                                try:
                                    obj = json.loads(line)
                                    if not cwd:
                                        cwd = obj.get('cwd') or obj.get('project') or obj.get('workingDirectory') or ''
                                    if obj.get('role') == 'user' or obj.get('type') in ('message', 'user'):
                                        c = obj.get('content')
                                        txt = ''
                                        if isinstance(c, list):
                                            for b in c:
                                                if isinstance(b, dict) and b.get('type') in ('input_text', 'text'):
                                                    txt = b.get('text', '')
                                                    break
                                        elif isinstance(c, str):
                                            txt = c
                                        if txt and not txt.startswith('<system-reminder') and not txt.startswith('<local-command'):
                                            if '<command-name>' in txt:
                                                if not first_command:
                                                    m_c = re.search(r'<command-name>\s*(.*?)\s*</command-name>', txt)
                                                    if m_c: first_command = m_c.group(1).strip()
                                            elif not first_real_prompt:
                                                first_real_prompt = txt[:150]
                                except Exception: pass
                except Exception: pass

                title = first_real_prompt or (f"⚡ {first_command}" if first_command else f"CodeBuddy Session {sid[:8]}")

                # Deduce project_name and project_path using resolve_slug
                proj_path = cwd
                proj_name = ''

                if cwd:
                    proj_name = extract_git_repo_name(get_git_repo_name_from_dir(cwd))
                    if not proj_name and not is_generic_path(cwd):
                        proj_name = os.path.basename(os.path.normpath(cwd))

                if not proj_name and folder_name:
                    rec_path = resolve_slug(folder_name)
                    if os.path.exists(rec_path):
                        proj_path = rec_path
                        proj_name = extract_git_repo_name(get_git_repo_name_from_dir(rec_path))
                        if not proj_name and not is_generic_path(rec_path):
                            proj_name = os.path.basename(os.path.normpath(rec_path))

                    if not proj_name or is_generic_name(proj_name):
                        proj_name = extract_project_from_slug(folder_name)

                if not proj_name or is_generic_name(proj_name):
                    proj_name = 'workspace'

                sessions.append({
                    'session_key': sid,
                    'agent_id': 'codebuddy',
                    'title': title,
                    'project_path': proj_path or '',
                    'project_name': proj_name,
                    'file_path': p,
                    'updated_at': mtime,
                    'message_count': count or 1
                })
        except Exception: pass

    # 8. Qoder
    qoder_dir = os.path.join(home, '.qoder', 'projects')
    if os.path.isdir(qoder_dir):
        try:
            q_files = sorted(glob.glob(os.path.join(qoder_dir, '*', '*.jsonl')), key=os.path.getmtime, reverse=True)[:50]
            for p in q_files:
                sid = os.path.basename(p)[:-6]
                mtime = int(os.path.getmtime(p) * 1000)
                folder_name = os.path.basename(os.path.dirname(p))
                title = ''
                cwd = ''
                count = 0
                first_real_prompt = ''
                first_command = ''
                try:
                    with open(p, 'r', encoding='utf-8', errors='ignore') as fp:
                        for line_idx, line in enumerate(fp):
                            line = line.strip()
                            if not line: continue
                            count += 1
                            if line_idx < 30:
                                try:
                                    obj = json.loads(line)
                                    if not cwd and obj.get('cwd'):
                                        cwd = obj.get('cwd')
                                    if not sid and obj.get('sessionId'):
                                        sid = obj.get('sessionId')
                                    if obj.get('type') == 'user':
                                        msg = obj.get('message') or {}
                                        c = msg.get('content') or obj.get('content') or ''
                                        if isinstance(c, str) and not c.startswith('<local-command') and not c.startswith('<system-reminder'):
                                            if '<command-name>' in c:
                                                if not first_command:
                                                    m_c = re.search(r'<command-name>\s*(.*?)\s*</command-name>', c)
                                                    if m_c: first_command = m_c.group(1).strip()
                                            elif not first_real_prompt:
                                                first_real_prompt = c[:150]
                                except Exception: pass
                except Exception: pass

                title = first_real_prompt or (f"⚡ {first_command}" if first_command else f"Qoder Session {sid[:8]}")

                pname = ''
                if cwd:
                    pname = extract_git_repo_name(get_git_repo_name_from_dir(cwd))
                    if not pname and not is_generic_path(cwd):
                        pname = os.path.basename(os.path.normpath(cwd))
                if not pname and folder_name:
                    rec_path = resolve_slug(folder_name.strip('-'))
                    if os.path.exists(rec_path):
                        cwd = rec_path
                        pname = extract_git_repo_name(get_git_repo_name_from_dir(rec_path))
                        if not pname and not is_generic_path(rec_path):
                            pname = os.path.basename(os.path.normpath(rec_path))
                    if not pname or is_generic_name(pname):
                        pname = extract_project_from_slug(folder_name)
                if not pname or is_generic_name(pname):
                    pname = 'workspace'

                sessions.append({
                    'session_key': sid,
                    'agent_id': 'qoder',
                    'title': title,
                    'project_path': cwd,
                    'project_name': pname,
                    'file_path': p,
                    'updated_at': mtime,
                    'message_count': count or 1
                })
        except Exception: pass

    print("___SESSIONS_JSON___" + json.dumps(sessions, ensure_ascii=False))

if __name__ == '__main__':
    collect_all()
'''
)

# --------------------------------------------------------------------------
# PowerShell collector for Windows
# --------------------------------------------------------------------------

COLLECTOR_SCRIPT_WIN = r'''
$ErrorActionPreference = "SilentlyContinue"
$sessions = @()
$homeDir = $HOME

# Claude
$claudeHist = Join-Path $homeDir ".claude\history.jsonl"
if (Test-Path $claudeHist) {
    $claudeMap = @{}
    Get-Content $claudeHist -Tail 300 | ForEach-Object {
        try {
            $obj = $_ | ConvertFrom-Json
            if ($obj.sessionId) {
                $sid = $obj.sessionId
                if (-not $claudeMap.ContainsKey($sid)) {
                    $proj = if ($obj.project) { $obj.project } else { "" }
                    $projName = if ($proj) { Split-Path $proj -Leaf } else { "default" }
                    $claudeMap[$sid] = @{
                        session_key = $sid
                        agent_id = "claude"
                        title = $obj.display
                        project_path = $proj
                        project_name = $projName
                        file_path = ""
                        updated_at = $obj.timestamp
                        message_count = 0
                    }
                }
                $claudeMap[$sid].message_count += 1
                if ($obj.timestamp -and ($obj.timestamp -gt $claudeMap[$sid].updated_at)) {
                    $claudeMap[$sid].updated_at = $obj.timestamp
                }
            }
        } catch {}
    }
    $sessions += $claudeMap.Values
}

# Codex
$codexIdx = Join-Path $homeDir ".codex\session_index.jsonl"
if (Test-Path $codexIdx) {
    $codexMap = @{}
    Get-Content $codexIdx -Tail 100 | ForEach-Object {
        try {
            $obj = $_ | ConvertFrom-Json
            if ($obj.id) {
                $sid = $obj.id
                $projPath = if ($obj.cwd) { $obj.cwd } else { "" }
                $projName = if ($projPath) { Split-Path $projPath -Leaf } else { "workspace" }
                if ($projName -eq "codex-workspace" -or -not $projName) { $projName = "workspace" }
                $codexMap[$sid] = @{
                    session_key = $sid
                    agent_id = "codex"
                    title = $obj.thread_name
                    project_path = $projPath
                    project_name = $projName
                    file_path = ""
                    updated_at = $obj.updated_at
                    message_count = 1
                }
            }
        } catch {}
    }
    $sessions += $codexMap.Values
}

$json = ConvertTo-Json -InputObject $sessions -Compress -Depth 4
Write-Output ("___SESSIONS_JSON___" + $json)
'''


# --------------------------------------------------------------------------
# Remote transcript query script builders
# --------------------------------------------------------------------------


def build_hermes_transcript_script(session_key: str, session_tail_id: str) -> str:
    """Build remote Python snippet querying Hermes SQLite messages read-only."""
    return f"""import sqlite3, json, os, sys
try:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass
{REMOTE_READONLY_SQLITE_HELPER}
p = os.path.expanduser('~/.hermes/state.db')
if os.path.isfile(p):
    con = open_readonly_sqlite(p, timeout=2.0)
    try:
        cur = con.cursor()
        cur.execute('SELECT role, content, reasoning, tool_calls, timestamp FROM messages WHERE session_id=? OR session_id=? ORDER BY id ASC', ({repr(session_key)}, {repr(session_tail_id)}))
        rows = cur.fetchall()
    finally:
        con.close()
    res = []
    for r in rows:
        role = r[0] or 'assistant'
        content = r[1] or ''
        thinking = r[2] or None
        tc_norm = None
        if r[3]:
            try:
                raw_tc = json.loads(r[3]) if isinstance(r[3], str) else r[3]
                if isinstance(raw_tc, list):
                    tc_norm = []
                    for c in raw_tc:
                        if isinstance(c, dict):
                            fn = c.get('function') or {{}}
                            t_name = fn.get('name') or c.get('name') or 'tool'
                            args = fn.get('arguments') or c.get('input') or c.get('arguments')
                            if isinstance(args, str):
                                try: args = json.loads(args)
                                except Exception: pass
                            tc_norm.append({{'id': c.get('id'), 'name': t_name, 'input': args}})
            except Exception: pass
        res.append({{'role': role, 'content': content, 'thinking': thinking, 'tool_calls': tc_norm, 'timestamp': r[4]}})
    print('___HERMES_JSON___' + json.dumps(res, ensure_ascii=False))
else:
    print('___HERMES_JSON___[]')
"""


def build_opencode_transcript_script(session_key: str) -> str:
    """Build remote Python snippet querying OpenCode SQLite messages and parts read-only."""
    return f"""import sqlite3, json, os, sys
try:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass
{REMOTE_READONLY_SQLITE_HELPER}
p = os.path.expanduser('~/.local/share/opencode/opencode.db')
if os.path.isfile(p):
    con = open_readonly_sqlite(p, timeout=2.0)
    try:
        cur = con.cursor()
        cur.execute('SELECT m.id, m.time_created, m.data, p.data FROM message m LEFT JOIN part p ON m.id=p.message_id WHERE m.session_id=? ORDER BY m.time_created ASC, p.time_created ASC, p.id ASC', ({repr(session_key)},))
        rows = cur.fetchall()
    finally:
        con.close()
    msgs = {{}}
    msg_order = []
    for mid, m_ts, mdata_str, pdata_str in rows:
        if mid not in msgs:
            msg_order.append(mid)
            mdata = json.loads(mdata_str) if mdata_str else {{}}
            msgs[mid] = {{
                'role': mdata.get('role') or 'user',
                'ts': mdata.get('time', {{}}).get('created') or m_ts,
                'content_parts': [],
                'thinking_parts': [],
                'tool_calls': []
            }}
        if pdata_str:
            try:
                pdata = json.loads(pdata_str)
                ptype = pdata.get('type')
                if ptype == 'text' and pdata.get('text'):
                    msgs[mid]['content_parts'].append(pdata['text'])
                elif ptype == 'reasoning' and pdata.get('text'):
                    msgs[mid]['thinking_parts'].append(pdata['text'])
                elif ptype == 'tool':
                    state = pdata.get('state') or {{}}
                    t_name = pdata.get('tool') or 'tool'
                    t_input = state.get('input') or {{}}
                    t_out = state.get('output')
                    call_dict = {{'name': t_name, 'input': t_input}}
                    if pdata.get('callID'):
                        call_dict['id'] = pdata.get('callID')
                    if t_out is not None:
                        call_dict['output'] = str(t_out)
                    msgs[mid]['tool_calls'].append(call_dict)
                elif ptype == 'patch':
                    call_dict = {{
                        'name': 'patch',
                        'input': {{
                            'hash': pdata.get('hash'),
                            'files': pdata.get('files') or []
                        }}
                    }}
                    if pdata.get('diff'):
                        call_dict['input']['diff'] = pdata.get('diff')
                    if pdata.get('files'):
                        call_dict['input']['path'] = pdata['files'][0]
                    msgs[mid]['tool_calls'].append(call_dict)
            except Exception: pass

    turns = []
    for mid in msg_order:
        m = msgs[mid]
        role = m['role']
        content = '\\n\\n'.join(c for c in m['content_parts'] if c).strip()
        thinking = '\\n\\n'.join(t for t in m['thinking_parts'] if t).strip()
        tools = m['tool_calls']
        if role == 'user':
            if content:
                turns.append({{'role': 'user', 'content': content, 'timestamp': m['ts']}})
        else:
            if content or thinking or tools:
                turns.append({{
                    'role': 'assistant',
                    'content': content,
                    'thinking': thinking or None,
                    'tool_calls': tools or None,
                    'timestamp': m['ts']
                }})

    print('___OPENCODE_JSON___' + json.dumps(turns, ensure_ascii=False))
else:
    print('___OPENCODE_JSON___[]')
"""


def build_codex_sqlite_transcript_script(session_key: str) -> str:
    """Build remote Python snippet querying Codex thread_history SQLite read-only."""
    return f"""import sqlite3, json, os, glob, sys
try:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass
{REMOTE_READONLY_SQLITE_HELPER}
home = os.path.expanduser('~')
dbs = sorted(glob.glob(os.path.join(home, '.codex', 'thread_history_*.sqlite')), reverse=True)
turns = []
sid = {repr(session_key)}
if dbs and os.path.isfile(dbs[0]):
    try:
        con = open_readonly_sqlite(dbs[0], timeout=2.0)
        try:
            cur = con.cursor()
            rows = cur.execute('SELECT item_type, item_json, created_at_ms FROM thread_items WHERE thread_id=? ORDER BY rollout_ordinal ASC', (sid,)).fetchall()
        finally:
            con.close()
        for itype, ijson_str, ts in rows:
            try:
                ijson = json.loads(ijson_str)
                if itype == 'userMessage':
                    c = ijson.get('content') or []
                    txt = ''.join(b.get('text', '') for b in c if isinstance(b, dict) and b.get('type') == 'text')
                    if txt: turns.append({{'role': 'user', 'content': txt, 'timestamp': ts}})
                elif itype == 'agentMessage':
                    txt = ijson.get('text') or ''
                    if txt: turns.append({{'role': 'assistant', 'content': txt, 'timestamp': ts}})
                elif itype in ('thought', 'reasoning'):
                    txt = ijson.get('text') or ijson.get('content') or ''
                    if txt: turns.append({{'role': 'assistant', 'content': '', 'thinking': txt, 'timestamp': ts}})
                elif itype == 'commandExecution':
                    cmd = ijson.get('command')
                    cwd = ijson.get('cwd')
                    out = ijson.get('aggregatedOutput') or ''
                    turns.append({{'role': 'tool', 'content': out, 'tool_calls': [{{'name': 'bash', 'input': {{'command': cmd, 'cwd': cwd}}}}], 'timestamp': ts}})
                elif itype == 'fileChange':
                    turns.append({{'role': 'tool', 'content': '', 'tool_calls': [{{'name': 'file_change', 'input': {{'changes': ijson.get('changes')}}}}], 'timestamp': ts}})
                elif itype == 'webSearch':
                    turns.append({{'role': 'tool', 'content': '', 'tool_calls': [{{'name': 'web_search', 'input': {{'query': ijson.get('query')}}}}], 'timestamp': ts}})
                elif itype == 'mcpToolCall':
                    turns.append({{'role': 'tool', 'content': '', 'tool_calls': [{{'name': ijson.get('tool'), 'input': ijson.get('arguments')}}], 'timestamp': ts}})
            except Exception: pass
    except Exception: pass
print('___CODEX_JSON___' + json.dumps(turns, ensure_ascii=False))
"""


def build_claude_history_script(session_key: str) -> str:
    """Build remote Python snippet extracting user prompts from ~/.claude/history.jsonl."""
    return f"""import json, os
hist = os.path.expanduser('~/.claude/history.jsonl')
sid = {repr(session_key)}
turns = []
if os.path.isfile(hist):
    with open(hist, 'r', encoding='utf-8', errors='ignore') as f:
        for line in f:
            if sid in line:
                try:
                    obj = json.loads(line)
                    if obj.get('sessionId') == sid:
                        turns.append({{'role': 'user', 'content': obj.get('display', ''), 'timestamp': obj.get('timestamp')}})
                except Exception: pass
print('___HIST_JSON___' + json.dumps(turns))
"""


def build_codex_history_script(session_key: str) -> str:
    """Build remote Python snippet extracting user prompts from ~/.codex/history.jsonl."""
    return f"""import json, os
hist = os.path.expanduser('~/.codex/history.jsonl')
sid = {repr(session_key)}
turns = []
if os.path.isfile(hist):
    with open(hist, 'r', encoding='utf-8', errors='ignore') as f:
        for line in f:
            if sid in line:
                try:
                    obj = json.loads(line)
                    if obj.get('session_id') == sid:
                        turns.append({{'role': 'user', 'content': obj.get('text', ''), 'timestamp': (obj.get('ts') or 0)*1000}})
                except Exception: pass
print('___HIST_JSON___' + json.dumps(turns))
"""
