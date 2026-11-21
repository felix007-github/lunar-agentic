"""Project answer strings from incremental JSON; final contracts still validate it."""


class AnswerProjection:
    def __init__(self, mode):
        self.mode = mode
        self.stack = []
        self.in_string = False
        self.is_key = False
        self.key = ''
        self.selected = False
        self.escape = False
        self.unicode = None
        self.surrogate = None
        self.primitive = False

    def path(self):
        if not self.stack:
            return ()
        top = self.stack[-1]
        return top['path'] + ((top['key'],) if top['kind'] == 'object' else (top['index'],))

    def complete(self):
        if self.stack:
            top = self.stack[-1]
            if top['kind'] == 'array':
                top['index'] += 1
            else:
                top['expect'] = 'comma'

    def feed(self, chunk):
        output = []

        def character(value):
            code = ord(value)
            if self.surrogate is not None:
                if 0xDC00 <= code <= 0xDFFF:
                    value = chr(0x10000 + ((self.surrogate - 0xD800) << 10) + code - 0xDC00)
                    self.surrogate = None
                else:
                    # Avoid emitting an isolated surrogate as invalid UTF-8.
                    self.surrogate = None
                    if self.selected:
                        output.append('\ufffd')
            if 0xD800 <= ord(value) <= 0xDBFF:
                self.surrogate = ord(value)
                return
            if self.is_key:
                self.key += value
            elif self.selected:
                output.append(value)

        for char in chunk:
            if self.in_string:
                if self.unicode is not None:
                    self.unicode += char
                    if len(self.unicode) == 4:
                        try:
                            character(chr(int(self.unicode, 16)))
                        except ValueError:
                            pass  # The final JSON parser will reject malformed output.
                        self.unicode = None
                    continue
                if self.escape:
                    self.escape = False
                    if char == 'u':
                        self.unicode = ''
                    else:
                        character({'n': '\n', 'r': '\r', 't': '\t', 'b': '\b', 'f': '\f'}.get(char, char))
                    continue
                if char == '\\':
                    self.escape = True
                elif char == '"':
                    self.in_string = False
                    self.surrogate = None
                    if self.is_key and self.stack:
                        self.stack[-1]['key'] = self.key
                        self.stack[-1]['expect'] = 'colon'
                    else:
                        self.complete()
                else:
                    character(char)
                continue
            if self.primitive:
                if char not in ',]} \t\r\n':
                    continue
                self.primitive = False
                self.complete()
            if char == '"':
                self.in_string = True
                self.is_key = bool(self.stack and self.stack[-1]['kind'] == 'object' and self.stack[-1]['expect'] == 'key')
                self.key = ''
                path = self.path()
                self.selected = not self.is_key and (
                    self.mode == 'reply' and path == ('content',)
                    or self.mode == 'summary' and (path in (('conclusion',), ('limitations',))
                        or len(path) == 3 and path[0] == 'points' and isinstance(path[1], int) and path[2] == 'text'))
                if self.selected and path == ('limitations',):
                    output.append('\n\n资料限制：')
                elif self.selected and len(path) == 3:
                    output.append('\n\n- ')
            elif char in '{[':
                self.stack.append({'kind': 'object' if char == '{' else 'array', 'path': self.path(), 'key': None, 'index': 0, 'expect': 'key' if char == '{' else 'value'})
            elif char in '}]':
                if self.stack:
                    self.stack.pop()
                self.complete()
            elif char == ':' and self.stack:
                self.stack[-1]['expect'] = 'value'
            elif char == ',' and self.stack:
                self.stack[-1]['expect'] = 'key' if self.stack[-1]['kind'] == 'object' else 'value'
                self.stack[-1]['key'] = None
            elif self.stack and char in '-0123456789tfn':
                self.primitive = True
        return ''.join(output)
