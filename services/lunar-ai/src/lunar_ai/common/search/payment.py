"""Shared language cues for Data Bank payment retrieval."""

import re
import unicodedata

PAYMENT_EVIDENCE = ("付款", "支付", "尾款", "预付款", "分期结算")

_SPOKEN_PAYMENT = re.compile(
    r"打钱|打款|给钱|付钱|(?:把钱|把款)(?:打给|转给)|"
    r"(?:钱|款)\s*(?:要|该|得)?\s*"
    r"(?:分(?:几|多少|[一二三四五六七八九十两0-9]+)(?:次|笔|期)|怎么|何时|啥时候|什么时候)\s*"
    r"(?:打款|转账|[打付转](?=$|[，。！？?!、；;\s呢吗呀吧]))"
)
_PAYMENT_SUBJECT = re.compile(
    r"付款|支付|结算|尾款|款项|转账|发票|收款|(?:最后|首|第一|下一|剩下)(?:一|那)?(?:笔|期)"
)
_OTHER_TOPIC = re.compile(
    r"保密|泄露|违约|争议|知识产权|解除|终止|应急|中断|复盘|归档|演练|培训|"
    r"法院|举证|英文|跨文档|两份合同|分别|各自|对比|比较|"
    r"(?:怎么|如何|谁来|由谁)验收|验收(?:流程|步骤|标准)"
)
_CLAUSE_BREAK = re.compile(r"[。!?;\n]+|以及|另外|同时|顺便|并且")


def has_spoken_payment(text: str) -> bool:
    return bool(_SPOKEN_PAYMENT.search(text))


def is_focused_spoken_payment(question: str) -> bool:
    """Enable section recovery only for short questions focused on a payment."""
    text = unicodedata.normalize("NFKC", question).strip()
    if len(text) > 200 or not has_spoken_payment(text) or _OTHER_TOPIC.search(text):
        return False
    return all(
        has_spoken_payment(part) or _PAYMENT_SUBJECT.search(part)
        for part in _CLAUSE_BREAK.split(text)
        if part.strip()
    )
