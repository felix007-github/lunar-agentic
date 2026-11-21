"""Replay a stored public search with frozen understanding and conversation."""

import copy
import json

from lunar_api.search.core.protocol import ServiceError


def require_replayable(source):
    task = source.get('task', {})
    messages = source.get('messages', [])
    if (source.get('executionKind', 'public') != 'public' or source.get('kind', 'search') != 'search'
            or source.get('traceCoverage', 'complete') != 'complete'
            or source.get('evaluation', {}).get('notApplicable')):
        raise ServiceError(400, '当前只支持重放完整的公开资料检索，不支持问候、澄清或失败的生成请求。')
    if (not isinstance(task.get('question'), str) or not task['question'].strip()
            or not isinstance(task.get('jurisdiction'), str) or not task['jurisdiction'].strip()
            or type(task.get('yearFrom')) is not int or not 0 <= task['yearFrom'] <= 2100
            or task.get('topic') not in ('合同 交付', '合同 付款')):
        raise ServiceError(400, '原请求没有可重放的完整搜索条件。')
    if (not isinstance(messages, list) or len(messages) < 2
            or messages[0].get('role') != 'system' or messages[-1].get('role') != 'user'):
        raise ServiceError(400, '原请求缺少实际总结提示，无法保证重放条件一致。')
    try:
        payload = json.loads(messages[-1]['content'])
        if (payload['question'] != task['question'] or not isinstance(payload['documents'], list)
                or payload.get('constraints') != {'jurisdiction':task['jurisdiction'],'yearFrom':task['yearFrom']}):
            raise ValueError
    except (ValueError, KeyError, TypeError) as error:
        raise ServiceError(400, '原请求的总结提示与问题不一致，不能重放。') from error


def preserve_context(source, messages):
    # Keep the recorded system instructions and history. Only the final payload
    # is rebuilt by the same summary builder with newly retrieved documents.
    messages[:] = [*copy.deepcopy(source['messages'][:-1]), messages[-1]]
