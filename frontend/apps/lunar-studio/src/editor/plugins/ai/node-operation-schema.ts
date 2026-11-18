// Public wire schema; parity checked against contracts/lunar-ai-edit-v1/schemas/node_operation.json.
export const AI_NODE_OPERATION_SCHEMA = {
  $schema: 'https://json-schema.org/draft/2020-12/schema',
  oneOf: [
    {
      type: 'object',
      properties: {
        operationId: {
          type: 'string',
          minLength: 1,
          maxLength: 256,
        },
        type: {
          type: 'string',
          const: 'edit_node',
        },
        target: {
          type: 'object',
          properties: {
            sourceKey: {
              type: 'string',
              minLength: 1,
              maxLength: 256,
            },
            parentSourceKey: {
              type: 'string',
              minLength: 1,
              maxLength: 256,
            },
            expectedTagName: {
              type: 'string',
              minLength: 1,
              maxLength: 128,
            },
          },
          required: ['sourceKey', 'parentSourceKey', 'expectedTagName'],
          additionalProperties: false,
        },
        action: {
          type: 'string',
          enum: ['delete'],
        },
      },
      required: ['operationId', 'type', 'target', 'action'],
      additionalProperties: false,
    },
    {
      type: 'object',
      properties: {
        operationId: {
          type: 'string',
          minLength: 1,
          maxLength: 256,
        },
        type: {
          type: 'string',
          const: 'edit_node',
        },
        target: {
          type: 'object',
          properties: {
            sourceKey: {
              type: 'string',
              minLength: 1,
              maxLength: 256,
            },
            parentSourceKey: {
              type: 'string',
              minLength: 1,
              maxLength: 256,
            },
            expectedTagName: {
              type: 'string',
              minLength: 1,
              maxLength: 128,
            },
          },
          required: ['sourceKey', 'parentSourceKey', 'expectedTagName'],
          additionalProperties: false,
        },
        action: {
          type: 'string',
          enum: ['replace', 'insert_before', 'insert_after'],
        },
        content: {
          type: 'array',
          minItems: 1,
          maxItems: 20,
          items: {
            type: 'object',
            properties: {
              tagName: {
                type: 'string',
                enum: [
                  'p',
                  'h1',
                  'h2',
                  'h3',
                  'h4',
                  'h5',
                  'h6',
                  'blockquote',
                  'ul',
                  'ol',
                  'table',
                ],
              },
              text: {
                type: 'string',
                maxLength: 20000,
              },
              children: {
                type: 'array',
                minItems: 1,
                maxItems: 256,
                items: {
                  type: 'object',
                  properties: {
                    tagName: {
                      type: 'string',
                      enum: [
                        'p',
                        'h1',
                        'h2',
                        'h3',
                        'h4',
                        'h5',
                        'h6',
                        'blockquote',
                        'ul',
                        'ol',
                        'li',
                        'table',
                        'thead',
                        'tbody',
                        'tfoot',
                        'tr',
                        'td',
                        'th',
                      ],
                    },
                    text: {
                      type: 'string',
                      maxLength: 20000,
                    },
                    children: {
                      type: 'array',
                      minItems: 1,
                      maxItems: 256,
                      items: {
                        type: 'object',
                        properties: {
                          tagName: {
                            type: 'string',
                            enum: [
                              'p',
                              'h1',
                              'h2',
                              'h3',
                              'h4',
                              'h5',
                              'h6',
                              'blockquote',
                              'ul',
                              'ol',
                              'li',
                              'table',
                              'thead',
                              'tbody',
                              'tfoot',
                              'tr',
                              'td',
                              'th',
                            ],
                          },
                          text: {
                            type: 'string',
                            maxLength: 20000,
                          },
                          children: {
                            type: 'array',
                            minItems: 1,
                            maxItems: 256,
                            items: {
                              type: 'object',
                              properties: {
                                tagName: {
                                  type: 'string',
                                  enum: [
                                    'p',
                                    'h1',
                                    'h2',
                                    'h3',
                                    'h4',
                                    'h5',
                                    'h6',
                                    'blockquote',
                                    'ul',
                                    'ol',
                                    'li',
                                    'table',
                                    'thead',
                                    'tbody',
                                    'tfoot',
                                    'tr',
                                    'td',
                                    'th',
                                  ],
                                },
                                text: {
                                  type: 'string',
                                  maxLength: 20000,
                                },
                                children: {
                                  type: 'array',
                                  minItems: 1,
                                  maxItems: 256,
                                  items: {
                                    type: 'object',
                                    properties: {
                                      tagName: {
                                        type: 'string',
                                        enum: [
                                          'p',
                                          'h1',
                                          'h2',
                                          'h3',
                                          'h4',
                                          'h5',
                                          'h6',
                                          'blockquote',
                                          'ul',
                                          'ol',
                                          'li',
                                          'table',
                                          'thead',
                                          'tbody',
                                          'tfoot',
                                          'tr',
                                          'td',
                                          'th',
                                        ],
                                      },
                                      text: {
                                        type: 'string',
                                        maxLength: 20000,
                                      },
                                      children: {
                                        type: 'array',
                                        minItems: 1,
                                        maxItems: 256,
                                        items: {
                                          type: 'object',
                                          properties: {
                                            tagName: {
                                              type: 'string',
                                              enum: [
                                                'p',
                                                'h1',
                                                'h2',
                                                'h3',
                                                'h4',
                                                'h5',
                                                'h6',
                                                'blockquote',
                                                'ul',
                                                'ol',
                                                'li',
                                                'table',
                                                'thead',
                                                'tbody',
                                                'tfoot',
                                                'tr',
                                                'td',
                                                'th',
                                              ],
                                            },
                                            text: {
                                              type: 'string',
                                              maxLength: 20000,
                                            },
                                          },
                                          required: ['tagName'],
                                          additionalProperties: false,
                                          oneOf: [
                                            {
                                              required: ['text'],
                                              not: {
                                                required: ['children'],
                                              },
                                            },
                                          ],
                                        },
                                      },
                                    },
                                    required: ['tagName'],
                                    additionalProperties: false,
                                    oneOf: [
                                      {
                                        required: ['text'],
                                        not: {
                                          required: ['children'],
                                        },
                                      },
                                      {
                                        required: ['children'],
                                        not: {
                                          required: ['text'],
                                        },
                                      },
                                    ],
                                  },
                                },
                              },
                              required: ['tagName'],
                              additionalProperties: false,
                              oneOf: [
                                {
                                  required: ['text'],
                                  not: {
                                    required: ['children'],
                                  },
                                },
                                {
                                  required: ['children'],
                                  not: {
                                    required: ['text'],
                                  },
                                },
                              ],
                            },
                          },
                        },
                        required: ['tagName'],
                        additionalProperties: false,
                        oneOf: [
                          {
                            required: ['text'],
                            not: {
                              required: ['children'],
                            },
                          },
                          {
                            required: ['children'],
                            not: {
                              required: ['text'],
                            },
                          },
                        ],
                      },
                    },
                  },
                  required: ['tagName'],
                  additionalProperties: false,
                  oneOf: [
                    {
                      required: ['text'],
                      not: {
                        required: ['children'],
                      },
                    },
                    {
                      required: ['children'],
                      not: {
                        required: ['text'],
                      },
                    },
                  ],
                },
              },
            },
            required: ['tagName'],
            additionalProperties: false,
            oneOf: [
              {
                required: ['text'],
                not: {
                  required: ['children'],
                },
              },
              {
                required: ['children'],
                not: {
                  required: ['text'],
                },
              },
            ],
          },
        },
      },
      required: ['operationId', 'type', 'target', 'action', 'content'],
      additionalProperties: false,
    },
    {
      type: 'object',
      properties: {
        operationId: {
          type: 'string',
          minLength: 1,
          maxLength: 256,
        },
        type: {
          type: 'string',
          const: 'edit_node',
        },
        target: {
          type: 'object',
          properties: {
            sourceKey: {
              type: 'string',
              minLength: 1,
              maxLength: 256,
            },
            parentSourceKey: {
              type: 'string',
              minLength: 1,
              maxLength: 256,
            },
            expectedTagName: {
              type: 'string',
              minLength: 1,
              maxLength: 128,
            },
          },
          required: ['sourceKey', 'parentSourceKey', 'expectedTagName'],
          additionalProperties: false,
        },
        action: {
          type: 'string',
          enum: ['move_before', 'move_after'],
        },
        destination: {
          type: 'object',
          properties: {
            sourceKey: {
              type: 'string',
              minLength: 1,
              maxLength: 256,
            },
            parentSourceKey: {
              type: 'string',
              minLength: 1,
              maxLength: 256,
            },
            expectedTagName: {
              type: 'string',
              minLength: 1,
              maxLength: 128,
            },
          },
          required: ['sourceKey', 'parentSourceKey', 'expectedTagName'],
          additionalProperties: false,
        },
      },
      required: ['operationId', 'type', 'target', 'action', 'destination'],
      additionalProperties: false,
    },
  ],
} as const;
