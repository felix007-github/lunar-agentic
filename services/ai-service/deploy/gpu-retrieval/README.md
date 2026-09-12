# GPU retrieval deployment

This deployment runs the multilingual `BAAI/bge-m3` model through Hugging Face
Text Embeddings Inference and stores dense vectors in Qdrant. Both services bind
to remote loopback only and must be reached through an SSH tunnel.

The Qdrant image uses the DaoCloud Docker Hub proxy because this server cannot
reach `registry-1.docker.io` directly. The proxied image remains pinned to
Qdrant `v1.19.0`.

The compose file targets an NVIDIA Turing GPU with compute capability 7.5 and
reserves GPU 0. It does not use GPU 1. TEI is pinned to the CUDA 12.2-based
`turing-1.6` image because the host uses NVIDIA driver 535; TEI 1.9 requires
CUDA 12.9 and does not start on this host. Both the TEI image digest and the
BGE-M3 model revision are pinned. The container loads the fixed snapshot from
the mounted cache in offline mode, so a restart does not depend on Hugging Face
availability or revision resolution.

The server reaches Hugging Face through `hf-mirror.com`. TEI 1.6's built-in
downloader expects a `Content-Range` response header that this mirror omits, so
the model must be downloaded into the shared cache before the first startup.

## Remote startup

Copy this directory to the remote workspace and run:

```bash
mkdir -p data/tei data/qdrant
bash download-model.sh
sudo docker compose up -d
sudo docker compose logs -f embedding
```

Remote health checks:

```bash
curl http://127.0.0.1:18080/health
curl http://127.0.0.1:16333/healthz
```

## Local tunnel

```powershell
ssh -N `
  -L 18080:127.0.0.1:18080 `
  -L 16333:127.0.0.1:16333 `
  gefei@10.123.4.202
```

Configure `services/ai-service/.env` without exposing the remote services:

```env
RETRIEVAL_PROVIDER=qdrant
AI_EMBEDDING_PROVIDER=openai-compatible
AI_EMBEDDING_ENDPOINT=http://127.0.0.1:18080/v1
AI_EMBEDDING_API_KEY=local-tei
AI_EMBEDDING_MODEL=text-embeddings-inference
AI_EMBEDDING_TIMEOUT_MS=60000
AI_EMBEDDING_MAX_RETRIES=2
AI_EMBEDDING_BATCH_SIZE=16
QDRANT_URL=http://127.0.0.1:16333
QDRANT_COLLECTION=lunar_ai_chunks_bge_m3
QDRANT_TIMEOUT_MS=60000
```

Then run `pnpm smoke:retrieval` from `services/ai-service`.

The tunnel is a local development dependency. Stop it with `Ctrl+C` when the
AI service no longer needs remote retrieval; the remote ports are intentionally
not exposed outside the server loopback interface.
