"""Offline E5 inference. No torch, network or remote code at runtime."""
from pathlib import Path
import os
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer
from .settings import ROOT

class Embedder:
    def __init__(self, threads=2):
        self.directory = ROOT / "models/e5-small"
        self.tokenizer = Tokenizer.from_file(str(self.directory / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=512)
        self.tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
        provider=os.environ.get('KH_EMBEDDING_PROVIDER','CPUExecutionProvider')
        if provider=='DmlExecutionProvider':
            opts.enable_mem_pattern=False
            opts.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL
            self.tokenizer.enable_padding(length=512,pad_id=1,pad_token='<pad>')
        model = self.directory / "model.int8.onnx"
        if not model.exists():
            model = self.directory / "model.onnx"
        self.session = ort.InferenceSession(str(model), opts, providers=[provider] if provider=='CPUExecutionProvider' else [provider,'CPUExecutionProvider'])
        self.inputs = {x.name for x in self.session.get_inputs()}

    def encode(self, texts, query=False, batch_size=12):
        vectors = []
        prefix = "query: " if query else "passage: "
        for offset in range(0, len(texts), batch_size):
            batch = self.tokenizer.encode_batch([prefix + t for t in texts[offset:offset+batch_size]])
            ids = np.asarray([t.ids for t in batch], dtype=np.int64)
            mask = np.asarray([t.attention_mask for t in batch], dtype=np.int64)
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self.inputs:
                feed["token_type_ids"] = np.zeros_like(ids)
            output = self.session.run(None, feed)[0]
            if output.ndim == 3:
                vector = (output * mask[..., None]).sum(axis=1) / mask.sum(axis=1)[:, None]
            else:
                vector = output
            vector = vector / np.maximum(np.linalg.norm(vector, axis=1, keepdims=True), 1e-12)
            vectors.append(vector.astype(np.float32))
        return np.concatenate(vectors) if vectors else np.empty((0,384), dtype=np.float32)
