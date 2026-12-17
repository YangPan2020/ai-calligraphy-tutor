"""Local visual inference adapter used by both recognition and the tutor."""
from dataclasses import dataclass
import json


DEFAULT_ENGINE = "ollama"
DEFAULT_MODEL = "qwen3-vl:4b-instruct"


@dataclass(frozen=True)
class LocalVisionAdapter:
    engine: str

    def generate(self, client, model, messages, *, schema=None, timeout=115, max_tokens=1200, temperature=.2, cancel=None):
        if cancel is not None and cancel.is_set():
            raise InterruptedError('已取消模型请求')
        stream = cancel is not None and self.engine == 'ollama'
        if self.engine == "ollama":
            native = []
            for message in messages:
                body = message["content"]
                if isinstance(body, list):
                    text = "\n".join(part["text"] for part in body if part["type"] == "text")
                    pictures = [part["image_url"]["url"].split(",",1)[1] for part in body
                                if part["type"] == "image_url"]
                    native.append({"role":message["role"],"content":text,"images":pictures})
                else:
                    native.append(message)
            payload = {"model":model,"messages":native,"think":False,"stream":False,
                       "options":{"num_ctx":4096 if model == "qwen4:35b-a3b" else 8192,
                                  "num_predict":max_tokens,"temperature":temperature}}
            if model == 'qwen4:35b-a3b':
                # Avoid the MTP draft path in Ollama's Windows CUDA runner.
                payload['options'].update(draft_num_predict=0, use_mmap=True)
            if stream:
                payload.update(stream=True, keep_alive='20s')
                if max_tokens <= 1200 and max((len(message.get('images', [])) for message in native), default=0) <= 1:
                    payload['options']['num_ctx'] = 4096
                payload['options']['num_thread'] = 4
            if schema is not None:
                payload["format"] = schema
            url = "http://127.0.0.1:11434/api/chat"
        elif self.engine == "llama.cpp":
            payload = {"model":model,"messages":messages,"temperature":temperature,
                       "max_tokens":max_tokens,"stream":False}
            url = "http://127.0.0.1:8080/v1/chat/completions"
        else:
            raise ValueError("未配置此本地推理后端")
        if stream:
            with client.post(url,json=payload,timeout=(5,timeout),allow_redirects=False,stream=True) as response:
                if response.status_code != 200:
                    raise ValueError(f'本地模型 HTTP {response.status_code}: {response.text[:300]}')
                chunks = []
                for line in response.iter_lines(chunk_size=512):
                    if cancel.is_set():
                        raise InterruptedError('已取消模型请求')
                    if not line:
                        continue
                    data = json.loads(line)
                    if data.get('error'):
                        raise ValueError(data['error'])
                    chunks.append(data.get('message', {}).get('content',''))
                    if data.get('done'):
                        return ''.join(chunks)
                raise ValueError('模型连接在完成前关闭')
        response = client.post(url,json=payload,timeout=(5,timeout),allow_redirects=False)
        if response.status_code != 200:
            raise ValueError(f"本地模型 HTTP {response.status_code}: {response.text[:300]}")
        data = response.json()
        content = (data["message"]["content"] if self.engine == "ollama"
                   else data["choices"][0]["message"]["content"])
        if not isinstance(content,str) or not content.strip():
            raise ValueError("模型未返回有效文本")
        return content
