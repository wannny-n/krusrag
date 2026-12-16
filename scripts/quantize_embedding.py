from pathlib import Path
from onnxruntime.quantization import quantize_dynamic,QuantType
root=Path(__file__).resolve().parents[1]
quantize_dynamic(str(root/'models/e5-small/model.onnx'),str(root/'models/e5-small/model.int8.onnx'),weight_type=QuantType.QInt8,per_channel=True,reduce_range=True)
print('Created local CPU INT8 embedding model')
