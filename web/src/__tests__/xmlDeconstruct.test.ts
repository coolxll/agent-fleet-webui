import { describe, expect, it } from 'vitest'
import {
  deconstructMessage,
  extractThinkingFromText,
  extractXmlToolCalls,
  stripAgentHarnessWrappers,
} from '../utils/xmlDeconstruct'

describe('xmlDeconstruct', () => {
  describe('extractThinkingFromText', () => {
    it('returns empty string and null for empty input', () => {
      expect(extractThinkingFromText('')).toEqual(['', null])
    })

    it('returns original text and null when no thinking tags exist', () => {
      expect(extractThinkingFromText('Hello world')).toEqual(['Hello world', null])
    })

    it('extracts closed thinking blocks across supported tag variants', () => {
      const input = [
        '<thinking>First step</thinking>',
        'Visible answer.',
        '<thought attr="1">Second step</thought>',
        '<reasoning>Third step</reasoning>',
      ].join('\n')

      const [clean, thinking] = extractThinkingFromText(input)
      expect(clean).toBe('Visible answer.')
      expect(thinking).toBe('First step\n\nSecond step\n\nThird step')
    })

    it('extracts unclosed trailing thinking block', () => {
      const input = 'Answer so far.\n<scratchpad>Still thinking...'
      const [clean, thinking] = extractThinkingFromText(input)
      expect(clean).toBe('Answer so far.')
      expect(thinking).toBe('Still thinking...')
    })
  })

  describe('extractXmlToolCalls', () => {
    it('returns empty string and empty array for empty input', () => {
      expect(extractXmlToolCalls('')).toEqual(['', []])
    })

    it('extracts <function_calls> containing <invoke> and typed <parameter> values', () => {
      const input = `Before
<function_calls>
  <invoke name="search_code">
    <parameter name="query">foo</parameter>
    <parameter name="limit">10</parameter>
    <parameter name="case_sensitive">false</parameter>
    <parameter name="ratio">0.75</parameter>
    <parameter name="extra">{"a":1}</parameter>
  </invoke>
</function_calls>
After`

      const [clean, calls] = extractXmlToolCalls(input)
      expect(clean).toBe('Before\n\nAfter')
      expect(calls).toEqual([
        {
          name: 'search_code',
          input: {
            query: 'foo',
            limit: 10,
            case_sensitive: false,
            ratio: 0.75,
            extra: { a: 1 },
          },
        },
      ])
    })

    it('extracts <write_file> with path attribute or child tags', () => {
      const attrInput = '<write_file path="/tmp/a.ts">const x = 1</write_file>'
      const [, attrCalls] = extractXmlToolCalls(attrInput)
      expect(attrCalls).toEqual([
        { name: 'write_file', input: { path: '/tmp/a.ts', content: 'const x = 1' } },
      ])

      const childInput = '<edit_file><path>/tmp/b.ts</path><content>hello</content></edit_file>'
      const [, childCalls] = extractXmlToolCalls(childInput)
      expect(childCalls).toEqual([
        { name: 'edit_file', input: { path: '/tmp/b.ts', content: 'hello' } },
      ])
    })

    it('extracts OpenCode directory XML blocks', () => {
      const input =
        '<path>/workspace/src</path><type>directory</type><entries><entry>index.ts</entry><entry>api.ts</entry></entries>'
      const [clean, calls] = extractXmlToolCalls(input)
      expect(clean).toBe('')
      expect(calls).toEqual([
        {
          name: 'directory',
          input: {
            path: '/workspace/src',
            type: 'directory',
            entries: ['index.ts', 'api.ts'],
          },
        },
      ])
    })

    it('extracts generic <tool_call> with JSON or XML child payload', () => {
      const jsonInput = '<tool_call>{"name":"run_cmd","arguments":{"cmd":"ls -la"}}</tool_call>'
      const [, jsonCalls] = extractXmlToolCalls(jsonInput)
      expect(jsonCalls).toEqual([{ name: 'run_cmd', input: { cmd: 'ls -la' } }])

      const xmlInput = '<tool_call><name>ping</name><host>127.0.0.1</host></tool_call>'
      const [, xmlCalls] = extractXmlToolCalls(xmlInput)
      expect(xmlCalls).toEqual([{ name: 'ping', input: { host: '127.0.0.1' } }])
    })
  })

  describe('stripAgentHarnessWrappers', () => {
    it('strips metadata tags and unwraps USER_REQUEST', () => {
      const input = [
        '<system-reminder>internal note</system-reminder>',
        '<ADDITIONAL_METADATA>meta</ADDITIONAL_METADATA>',
        '<USER_REQUEST>Fix the bug</USER_REQUEST>',
      ].join('\n')

      expect(stripAgentHarnessWrappers(input)).toBe('Fix the bug')
    })

    it('formats Claude Code command tags and strips local-command wrappers', () => {
      const input =
        '<command-name>/status</command-name><command-message>Show status</command-message><local-command-stdout>OK</local-command-stdout>'
      expect(stripAgentHarnessWrappers(input)).toBe('⚡ Command: /status (Show status)OK')
    })

    it('unwraps untrusted_tool_result and strips Hermes model switch note', () => {
      const input =
        '[Note: model was just switched from A to B]\n<untrusted_tool_result>The following content was retrieved from web:\nActual body</untrusted_tool_result>'
      expect(stripAgentHarnessWrappers(input)).toBe('Actual body')
    })
  })

  describe('deconstructMessage', () => {
    it('runs thinking extraction, XML tool call parsing, and wrapper stripping together', () => {
      const raw = [
        '<thinking>Plan the edit</thinking>',
        '<system-reminder>hidden</system-reminder>',
        '<invoke name="read_file"><parameter name="path">README.md</parameter></invoke>',
        '<USER_REQUEST>Done reading.</USER_REQUEST>',
      ].join('\n')

      expect(deconstructMessage(raw)).toEqual({
        content: 'Done reading.',
        thinking: 'Plan the edit',
        tool_calls: [{ name: 'read_file', input: { path: 'README.md' } }],
      })
    })
  })
})
