import { useMemo } from "react";
import { useAppDispatch, useAppSelector } from "../useStore";
import { chatActions, selectDocumentChat, type ChatRequestState } from "../../store/slices/chat-slice";
import type { AiRequestProgressStep } from "../../models/assistant/ai-request-progress";

export function useChatRequestState(documentId: string, sessionId: string) {
  const dispatch = useAppDispatch();
  const request = useAppSelector((state) => selectDocumentChat(state, documentId).request);
  const actions = useMemo(() => {
    const scope = { documentId, sessionId };
    const update = (patch: Partial<ChatRequestState>) => {
      dispatch(chatActions.requestUpdated({ ...scope, patch }));
    };
    return {
      setBusy: (busy: boolean) => update({ busy }),
      setStreamedMessage: (text: string) => update({ text }),
      setRequestPhase: (phase: ChatRequestState["phase"]) => update({ phase }),
      setRequestProgress: (progress: readonly AiRequestProgressStep[]) => update({ progress: [...progress] }),
      setModelProcessingStartedAt: (modelStartedAt: number | undefined) => update({ modelStartedAt }),
      setModelElapsedSeconds: (elapsedSeconds: number) => update({ elapsedSeconds }),
      setActiveRequestId: (requestId: string | undefined) => update({ requestId }),
      appendStreamDelta: (requestId: string, delta: string) => {
        dispatch(chatActions.streamDeltaReceived({ ...scope, requestId, delta }));
      },
      showProgress: (step: AiRequestProgressStep) => {
        dispatch(chatActions.progressReceived({ ...scope, step }));
      },
    };
  }, [dispatch, documentId, sessionId]);
  return {
    busy: request.busy, streamedMessage: request.text, requestPhase: request.phase,
    requestProgress: request.progress, modelProcessingStartedAt: request.modelStartedAt,
    modelElapsedSeconds: request.elapsedSeconds, ...actions,
  };
}
