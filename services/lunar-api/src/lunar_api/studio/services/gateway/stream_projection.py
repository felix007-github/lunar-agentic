"""Only display message text; never stream executable fields or raw model JSON."""

import re


class MessageProjection:
    def __init__(self, allow_plain=True):
        self.allow_plain = allow_plain
        self.mode = "start"
        self.depth = 0
        self.in_string = self.escaped = False
        self.unicode = None
        self.token = self.key = self.kind = self.message = ""
        self.reading_key = True
        self.emitted = 0

    def push(self, chunk):
        for char in chunk:
            self.consume(char)
        if self.mode != "plain" and self.kind != "message":
            return ""
        message = self.message.encode("utf-16-le", errors="surrogatepass").decode(
            "utf-16-le", errors="ignore"
        )
        delta = message[self.emitted :]
        self.emitted = len(message)
        return delta

    def consume(self, char):
        if self.mode == "ignore":
            return
        if self.mode == "start":
            if char.isspace():
                return
            if char == "`":
                self.mode = "fence"
                return
            if char == "{":
                self.mode, self.depth = "json", 1
                return
            if char in ("[", '"') or not self.allow_plain:
                self.mode = "ignore"
                return
            self.mode = "plain"
        if self.mode == "fence":
            if char == "\n":
                self.mode = "start"
            return
        if self.mode == "plain":
            if char != "\0" and len(self.message) < 100000:
                self.message += char
            return
        if self.in_string:
            self.string(char)
        elif char == '"':
            self.in_string, self.token = True, ""
        elif char in "{[":
            self.depth += 1
        elif char in "}]":
            self.depth -= 1
            if self.depth == 0:
                self.mode = "ignore"
        elif self.depth == 1 and char == ":":
            self.reading_key = False
        elif self.depth == 1 and char == ",":
            self.reading_key, self.key = True, ""

    def append(self, char):
        if self.depth != 1:
            return
        if self.reading_key or self.key == "kind":
            if len(self.token) < 100:
                self.token += char
        elif self.key == "message" and len(self.message) < 100000:
            self.message += char

    def string(self, char):
        if self.unicode is not None:
            if not re.fullmatch("[0-9a-fA-F]", char):
                self.mode = "ignore"
                return
            self.unicode += char
            if len(self.unicode) == 4:
                self.append(chr(int(self.unicode, 16)))
                self.unicode = None
        elif self.escaped:
            self.escaped = False
            if char == "u":
                self.unicode = ""
            else:
                escapes = {
                    '"': '"',
                    "\\": "\\",
                    "/": "/",
                    "b": "\b",
                    "f": "\f",
                    "n": "\n",
                    "r": "\r",
                    "t": "\t",
                }
                if char in escapes:
                    self.append(escapes[char])
                else:
                    self.mode = "ignore"
        elif char == "\\":
            self.escaped = True
        elif char == '"':
            self.in_string = False
            if self.depth == 1:
                if self.reading_key:
                    self.key = self.token
                elif self.key == "kind":
                    self.kind = self.token
        else:
            self.append(char)
