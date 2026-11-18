// @ts-nocheck
import { readFileSync, readdirSync } from 'fs';
import { dirname, join, parse, resolve } from 'path';
import { AI_NODE_OPERATION_SCHEMA } from '../../plugins/ai/node-operation-schema';
import {
  AI_DEFAULT_CONTEXT_CONTENT_CHARACTERS,
  AI_DOCUMENT_STRUCTURE_VERSION,
  AI_EDIT_PROTOCOL_VERSION,
  AI_MAX_CONTEXT_CONTENT_CHARACTERS,
  AI_MAX_DOCUMENT_EDIT_CANDIDATES,
  AI_MAX_DOCUMENT_STRUCTURE_BLOCKS,
  AI_MAX_CONVERSATION_CONTENT_CHARACTERS,
  AI_MAX_CONVERSATION_EXCHANGES,
  AI_MAX_EDIT_OPERATIONS,
  AI_EDIT_PROPOSAL_JSON_SCHEMA,
  AI_TEXT_OFFSET_UNIT,
  AiEditProtocolError,
  parseAiEditProposal,
  safeParseAiEditProposal,
} from '../../plugins/ai/index';

function findContractDirectory() {
  let directory = resolve(process.cwd());
  const root = parse(directory).root;
  while (directory !== root) {
    const candidate = join(
      directory,
      'contracts',
      'lunar-ai-edit-v1',
      'contract.json'
    );
    try {
      readFileSync(candidate, 'utf8');
      return dirname(candidate);
    } catch (error) {
      if (error?.code !== 'ENOENT') {
        throw error;
      }
    }
    directory = dirname(directory);
  }
  throw new Error('Unable to locate contracts/lunar-ai-edit-v1.');
}

function findContractFile(...segments: string[]) {
  return JSON.parse(readFileSync(join(findContractDirectory(), ...segments), 'utf8'));
}

function createProposal() {
  return {
    protocolVersion: AI_EDIT_PROTOCOL_VERSION,
    offsetUnit: AI_TEXT_OFFSET_UNIT,
    requestId: 'request-1',
    proposalId: 'proposal-1',
    baseVersion: { generation: 3, revision: 28 },
    summary: 'Replace selected text.',
    operations: [
      {
        operationId: 'operation-1',
        type: 'replace_text',
        target: {
          sourceKey: 'text-17',
          from: 4,
          to: 7,
          expectedText: 'cat',
        },
        value: 'fox',
      },
    ],
  };
}

describe('Lunar AI edit protocol', () => {
  it('uses the canonical generic node operation schema', () => {
    expect(AI_NODE_OPERATION_SCHEMA).toEqual(findContractFile('schemas', 'node_operation.json'));
  });
  const proposalFixtures = readdirSync(join(findContractDirectory(), 'fixtures'))
    .filter(name => name.endsWith('-proposal.json'))
    .sort();

  it.each(proposalFixtures)('accepts shared proposal fixture %s', name => {
    const proposal = findContractFile('fixtures', name);
    expect(parseAiEditProposal(proposal)).toEqual(proposal);
  });

  it('matches the repository protocol contract and shared proposal fixture', () => {
    const contract = findContractFile('contract.json');
    const proposal = findContractFile('fixtures', 'replace-text-proposal.json');
    const wrapProposal = findContractFile(
      'fixtures',
      'wrap-selection-proposal.json'
    );
    const formatProposal = findContractFile(
      'fixtures',
      'format-selection-proposal.json'
    );
    const multiTextProposal = findContractFile(
      'fixtures',
      'replace-selection-proposal.json'
    );
    const multiBlockProposal = findContractFile(
      'fixtures',
      'replace-block-range-proposal.json'
    );
    const mathProposal = findContractFile(
      'fixtures',
      'set-math-latex-proposal.json'
    );
    const insertMathProposal = findContractFile(
      'fixtures',
      'insert-math-proposal.json'
    );
    const summaryProposal = findContractFile(
      'fixtures',
      'upsert-summary-proposal.json'
    );

    expect(AI_EDIT_PROTOCOL_VERSION).toBe(contract.protocolVersion);
    expect(AI_TEXT_OFFSET_UNIT).toBe(contract.offsetUnit);
    expect(AI_MAX_EDIT_OPERATIONS).toBe(contract.maxEditOperations);
    expect(AI_MAX_DOCUMENT_EDIT_CANDIDATES).toBe(
      contract.maxDocumentEditCandidates
    );
    expect(AI_DOCUMENT_STRUCTURE_VERSION).toBe(
      contract.documentStructureVersion
    );
    expect(AI_MAX_DOCUMENT_STRUCTURE_BLOCKS).toBe(
      contract.maxDocumentStructureBlocks
    );
    expect(parseAiEditProposal(summaryProposal)).toEqual(summaryProposal);
    expect(contract.allowedOperations).toEqual([
      'replace_text',
      'wrap_selection',
      'format_selection',
      'replace_selection',
      'replace_block_range',
      'set_math_latex',
      'insert_math',
      'upsert_summary',
      'edit_node',
    ]);
    expect(contract.contextScopes).toEqual([
      'focused-block',
      'surrounding',
      'document-outline',
      'full-document',
    ]);
    expect(AI_DEFAULT_CONTEXT_CONTENT_CHARACTERS).toBe(
      contract.defaultContextContentCharacters
    );
    expect(AI_MAX_CONTEXT_CONTENT_CHARACTERS).toBe(
      contract.maxContextContentCharacters
    );
    expect(AI_MAX_CONVERSATION_EXCHANGES).toBe(
      contract.maxConversationExchanges
    );
    expect(AI_MAX_CONVERSATION_CONTENT_CHARACTERS).toBe(
      contract.maxConversationContentCharacters
    );
    expect(parseAiEditProposal(proposal)).toEqual(proposal);
    expect(parseAiEditProposal(wrapProposal)).toEqual(wrapProposal);
    expect(parseAiEditProposal(formatProposal)).toEqual(formatProposal);
    expect(parseAiEditProposal(multiTextProposal)).toEqual(multiTextProposal);
    expect(parseAiEditProposal(multiBlockProposal)).toEqual(multiBlockProposal);
    expect(parseAiEditProposal(mathProposal)).toEqual(mathProposal);
    expect(parseAiEditProposal(insertMathProposal)).toEqual(insertMathProposal);
  });

  it('parses a strict v1 replace_text proposal', () => {
    expect(parseAiEditProposal(createProposal())).toEqual(createProposal());
  });

  it('keeps summary operations structural and rejects model-supplied targets', () => {
    const proposal = findContractFile(
      'fixtures',
      'upsert-summary-proposal.json'
    );
    proposal.operations[0].target = { sourceKey: 'invented' };

    const result = safeParseAiEditProposal(proposal);

    expect(result.success).toBe(false);
    expect(result.error.issues).toContainEqual(
      expect.objectContaining({
        code: 'unknown-field',
        path: '$.operations[0].target',
      })
    );
  });

  it('parses a strict multi-tag format_selection proposal', () => {
    const proposal = createProposal();
    proposal.operations = [
      {
        operationId: 'operation-format',
        type: 'format_selection',
        target: {
          sourceKey: 'text-17',
          from: 4,
          to: 7,
          expectedText: 'cat',
        },
        addTags: ['b', 'i'],
        removeTags: ['u'],
      },
    ];

    expect(parseAiEditProposal(proposal)).toEqual(proposal);
  });

  it('parses non-overlapping format_selection operations as one batch', () => {
    const proposal = createProposal();
    proposal.operations = [
      {
        operationId: 'format-first',
        type: 'format_selection',
        target: {
          sourceKey: 'text-17',
          from: 0,
          to: 3,
          expectedText: 'The',
        },
        addTags: ['b'],
        removeTags: [],
      },
      {
        operationId: 'format-second',
        type: 'format_selection',
        target: {
          sourceKey: 'text-17',
          from: 4,
          to: 7,
          expectedText: 'cat',
        },
        addTags: ['i'],
        removeTags: [],
      },
    ];

    expect(parseAiEditProposal(proposal)).toEqual(proposal);
    proposal.operations.push(createProposal().operations[0]);
    expect(safeParseAiEditProposal(proposal)).toEqual(
      expect.objectContaining({
        success: false,
      })
    );
  });

  it('rejects invalid, empty, duplicate, conflicting, or extended format tags', () => {
    const proposal = createProposal();
    proposal.operations = [
      {
        operationId: 'operation-format',
        type: 'format_selection',
        target: {
          sourceKey: 'text-17',
          from: 4,
          to: 4,
          expectedText: '',
        },
        addTags: ['b', 'b', 'script', 'sup', 'sub'],
        removeTags: ['b'],
        attrs: { class: 'untrusted' },
      },
      createProposal().operations[0],
    ];

    const result = safeParseAiEditProposal(proposal);

    expect(result.success).toBe(false);
    expect(result.error.issues).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          code: 'invalid-value',
          path: '$.operations[0].addTags[1]',
        }),
        expect.objectContaining({
          code: 'invalid-value',
          path: '$.operations[0].addTags[2]',
        }),
        expect.objectContaining({
          code: 'invalid-value',
          path: '$.operations[0].addTags',
        }),
        expect.objectContaining({
          code: 'unknown-field',
          path: '$.operations[0].attrs',
        }),
        expect.objectContaining({
          code: 'invalid-value',
          path: '$.operations[0].target',
        }),
        expect.objectContaining({
          code: 'invalid-value',
          path: '$.operations',
        }),
      ])
    );
  });

  it('rejects format_selection when both tag arrays are empty', () => {
    const proposal = createProposal();
    proposal.operations = [
      {
        operationId: 'operation-empty-format',
        type: 'format_selection',
        target: {
          sourceKey: 'text-17',
          from: 4,
          to: 7,
          expectedText: 'cat',
        },
        addTags: [],
        removeTags: [],
      },
    ];

    expect(safeParseAiEditProposal(proposal)).toEqual(
      expect.objectContaining({
        success: false,
      })
    );
  });

  it('allows non-overlapping text and math operations in one atomic proposal', () => {
    const proposal = createProposal();
    proposal.operations.push({
      operationId: 'operation-math',
      type: 'set_math_latex',
      target: {
        sourceKey: 'math-1',
        expectedTagName: 'span',
        expectedDisplay: 'inline',
        expectedLatex: 'x^2',
      },
      value: 'x^3',
    });

    expect(parseAiEditProposal(proposal)).toEqual(proposal);
  });

  it('uses UTF-16 code-unit offsets for astral Unicode characters', () => {
    const proposal = createProposal();
    proposal.operations[0].target = {
      sourceKey: 'text-emoji',
      from: 4,
      to: 6,
      expectedText: '😀',
    };

    expect(parseAiEditProposal(proposal).operations[0].target).toEqual(
      proposal.operations[0].target
    );
  });

  it('rejects unknown fields and unsupported operation types', () => {
    const proposal = createProposal();
    proposal.untrusted = true;
    proposal.operations[0].type = 'replace_html';

    const result = safeParseAiEditProposal(proposal);

    expect(result.success).toBe(false);
    expect(result.error.issues).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ code: 'unknown-field', path: '$.untrusted' }),
        expect.objectContaining({
          code: 'invalid-value',
          path: '$.operations[0].type',
        }),
      ])
    );
  });

  it('rejects a range whose expectedText has a different UTF-16 length', () => {
    const proposal = createProposal();
    proposal.operations[0].target.to = 8;

    expect(() => parseAiEditProposal(proposal)).toThrow(AiEditProtocolError);
    const result = safeParseAiEditProposal(proposal);
    expect(result.success).toBe(false);
    expect(result.error.issues).toContainEqual(
      expect.objectContaining({
        code: 'invalid-value',
        path: '$.operations[0].target.expectedText',
      })
    );
  });

  it('rejects a no-op replacement', () => {
    const proposal = createProposal();
    proposal.operations[0].value = 'cat';

    const result = safeParseAiEditProposal(proposal);

    expect(result.success).toBe(false);
    expect(result.error.issues).toContainEqual(
      expect.objectContaining({
        code: 'invalid-value',
        path: '$.operations[0].value',
      })
    );
  });

  it('rejects duplicate operation ids and overlapping base-document ranges', () => {
    const proposal = createProposal();
    proposal.operations.push({
      operationId: 'operation-1',
      type: 'replace_text',
      target: {
        sourceKey: 'text-17',
        from: 6,
        to: 9,
        expectedText: 't i',
      },
      value: 'X',
    });

    const result = safeParseAiEditProposal(proposal);

    expect(result.success).toBe(false);
    expect(result.error.issues).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ code: 'duplicate-operation-id' }),
        expect.objectContaining({ code: 'overlapping-operations' }),
      ])
    );
  });

  it('publishes a strict JSON Schema for backend structured output', () => {
    expect(AI_EDIT_PROPOSAL_JSON_SCHEMA.additionalProperties).toBe(false);
    expect(AI_EDIT_PROPOSAL_JSON_SCHEMA.properties.operations.minItems).toBe(1);
    const operationSchemas =
      AI_EDIT_PROPOSAL_JSON_SCHEMA.properties.operations.items.oneOf;
    expect(
      [...new Set(operationSchemas.map((operation) => operation.properties.type.const))]
    ).toEqual([
      'replace_text',
      'wrap_selection',
      'format_selection',
      'replace_selection',
      'replace_block_range',
      'set_math_latex',
      'insert_math',
      'upsert_summary',
      'edit_node',
    ]);
    const legacyWrapSchema = operationSchemas[1];
    expect(legacyWrapSchema.properties.tagName.enum).toContain('b');
    const formatSchema = operationSchemas[2];
    expect(formatSchema.additionalProperties).toBe(false);
    expect(formatSchema.properties.target.additionalProperties).toBe(false);
    expect(
      formatSchema.properties.target.properties.expectedText.minLength
    ).toBe(1);
    expect(formatSchema.properties.addTags.uniqueItems).toBe(true);
    expect(formatSchema.properties.addTags.items.enum).toEqual([
      'b',
      'i',
      'u',
      's',
      'mark',
      'code',
      'sup',
      'sub',
    ]);
  });

  it('rejects duplicate block keys and multiline block replacements', () => {
    const proposal = findContractFile(
      'fixtures',
      'replace-block-range-proposal.json'
    );
    proposal.operations[0].target.sourceUnitKeys = [
      'paragraph-1',
      'paragraph-1',
    ];
    proposal.operations[0].value = 'First\nSecond';

    const result = safeParseAiEditProposal(proposal);

    expect(result.success).toBe(false);
    expect(result.error.issues).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          path: '$.operations[0].target.sourceUnitKeys',
        }),
        expect.objectContaining({ path: '$.operations[0].value' }),
      ])
    );
  });
});
