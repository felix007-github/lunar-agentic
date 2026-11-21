import json
from lunar_api.loop.core.protocol import ServiceError, parse_object


class RSIObserver:
    def messages(self,before,skill,memories,observed=None,human_review=None):
        data={"currentSkill":skill,"development":{"task":before["task"],"trace":before["trace"],"summary":before["summary"],"evaluation":before["evaluation"]},"verifiedMemory":memories}
        if observed:data['observedRequest']={k:observed[k] for k in ('id','task','trace','summary','evaluation')}
        if human_review:data['humanReview']=human_review
        return [{"role":"system","content":"你是 RSI skill 改进 Agent。根据法律搜索 Agent 的真实执行记录和程序检查，提出通用的可执行 skill，不能修改工具代码、资料库、生成指令或评分器。只看开发题，其他任务不提供给你。检索工具支持 bindConstraints=true 时绑定当前请求的地区和起始年份；false 不传约束。可选 check_scope 工具只过滤当前已检索资料，不能补回漏检资料。输出 JSON，且仅含 name、reason、steps。steps 必须以 {\"tool\":\"search_documents\",\"bindConstraints\":布尔值,\"limit\":2} 开始，包含一次 {\"tool\":\"open_documents\"}，可选一次 {\"tool\":\"check_scope\"}，最后是 {\"tool\":\"compose_summary\"}。最多4步，不得输出额外参数或任意代码。"},
                {"role":"user","content":json.dumps(data,ensure_ascii=False)}]

    def candidate(self,raw):
        value=parse_object(raw)
        if set(value)!={'name','reason','steps'} or any(not isinstance(value.get(k),str) or not value[k].strip() or len(value[k])>1200 for k in ('name','reason')) or not isinstance(value.get('steps'),list) or not 3<=len(value['steps'])<=4:
            raise ServiceError(502,'RSI 提案结构无效，未生成可发布的候选 skill。')
        return value
