from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import torch
import torch.nn as nn
from torch.utils.data import Dataset, DataLoader
import math
import os
from tokenizers import Tokenizer
import torch.nn.functional as F
import warnings
from torchvision import models, transforms
from torchvision.models import ResNet50_Weights
from PIL import Image
import io
import base64
import numpy as np
import json

# 抑制PyTorch警告
warnings.filterwarnings("ignore", message="enable_nested_tensor is True, but self.use_nested_tensor is False")

# ========== 设备设置 ==========
device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
print(f"Using device: {device}")

# ========== 文本生成相关配置 ==========
# 超参数
SEQ_LEN = 512
BATCH_SIZE = 16
DROPOUT = 0.1

# 模型参数 - 与模型文件匹配
D_MODEL = 512  # 修改为512
NHEAD = 8  # 修改为8（因为512/64=8，符合注意力头数要求）
NUM_LAYERS = 8
DIM_FEEDFORWARD = 1024  # 修改为1024（通常是d_model的2倍）
MAX_LENGTH = 1024

BEST_MODEL_PATH = './model/optimized_transformer_best_3.3124.pth'


class GPTLikeLM(nn.Module):
    def __init__(self, vocab_size, d_model=512, nhead=8, num_layers=8, dim_feedforward=1024, dropout=0.1,
                 max_len=MAX_LENGTH):
        super().__init__()
        self.d_model = d_model
        self.embedding = nn.Embedding(vocab_size, d_model)
        self.pos_encoding = PositionalEncoding(d_model, max_len)

        encoder_layer = nn.TransformerEncoderLayer(
            d_model=d_model,
            nhead=nhead,
            dim_feedforward=dim_feedforward,
            dropout=dropout,
            activation='gelu',
            batch_first=True,
            norm_first=True  # 改进训练稳定性
        )
        self.transformer = nn.TransformerEncoder(encoder_layer, num_layers=num_layers)
        self.out_proj = nn.Linear(d_model, vocab_size)

    def forward(self, x):
        mask = self._generate_square_subsequent_mask(x.size(1)).to(x.device)
        x = self.embedding(x) * math.sqrt(self.d_model)
        x = self.pos_encoding(x)
        x = self.transformer(x, mask=mask)
        return self.out_proj(x)

    def _generate_square_subsequent_mask(self, sz):
        mask = torch.triu(torch.ones(sz, sz), diagonal=1)
        return mask.masked_fill(mask == 1, float('-inf'))


class PositionalEncoding(nn.Module):
    def __init__(self, d_model, max_len=1024):
        super().__init__()
        pe = torch.zeros(max_len, d_model)
        position = torch.arange(0, max_len, dtype=torch.float).unsqueeze(1)
        div_term = torch.exp(torch.arange(0, d_model, 2).float() * (-math.log(10000.0) / d_model))
        pe[:, 0::2] = torch.sin(position * div_term)
        pe[:, 1::2] = torch.cos(position * div_term)
        self.register_buffer('pe', pe.unsqueeze(0))

    def forward(self, x):
        return x + self.pe[:, :x.size(1), :]


# ========== 狗识别相关配置 ==========
# 狗识别模型配置
dog_checkpoint_path = './model/cnn_dog_checkpoint.pth'
num_classes = 125  # 根据你的数据集调整


def initialize_dog_model(feature_extract=False):
    model = models.resnet50(weights=ResNet50_Weights.IMAGENET1K_V1)
    if feature_extract:
        for param in model.parameters():
            param.requires_grad = False
    num_ftrs = model.fc.in_features
    # 添加Dropout减少过拟合
    model.fc = nn.Sequential(
        nn.Dropout(0.3),  # 提高dropout
        nn.Linear(num_ftrs, num_classes)
    )
    return model


def get_transform():
    return transforms.Compose([
        transforms.Resize(256),
        transforms.CenterCrop(224),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])
    ])


def load_dog_model_and_classes():
    # 初始化模型
    model = initialize_dog_model(feature_extract=False)

    # 加载检查点
    if not os.path.exists(dog_checkpoint_path):
        raise FileNotFoundError(f"模型文件不存在: {dog_checkpoint_path}")

    checkpoint = torch.load(dog_checkpoint_path, map_location=device, weights_only=True)
    model.load_state_dict(checkpoint['state_dict'])
    model = model.to(device)
    model.eval()

    # 加载类别名（需要从训练目录获取）
    # 假设类别名保存在 classes.json 文件中
    classes_file = 'classes.json'
    if os.path.exists(classes_file):
        with open(classes_file, 'r', encoding='utf-8') as f:
            class_names = json.load(f)
    else:
        # 如果没有classes.json，尝试从训练目录加载
        train_dir = '../data/classification_data/train'
        if os.path.exists(train_dir):
            import torchvision.datasets as datasets
            train_dataset = datasets.ImageFolder(train_dir)
            class_names = train_dataset.classes
            # 保存类别名以备后续使用
            with open(classes_file, 'w', encoding='utf-8') as f:
                json.dump(class_names, f, ensure_ascii=False)
        else:
            raise FileNotFoundError("无法找到训练数据目录来获取类别名")

    return model, class_names


# 加载模型和类别名
try:
    dog_model, dog_class_names = load_dog_model_and_classes()
    print(f"✅ 狗识别模型加载成功，共有 {len(dog_class_names)} 个类别")
except Exception as e:
    print(f"❌ 狗识别模型加载失败: {e}")
    dog_model, dog_class_names = None, []


# ========== 优化版文本生成函数 ==========
@torch.no_grad()
def generate(
        prompt: str = "",
        max_new_tokens: int = 100,
        temperature: float = 1.0,
        top_k: int = 50,
        top_p: float = 0.95,
        repetition_penalty: float = 1.0,
        no_repeat_ngram_size: int = 0,
        dynamic_temperature: bool = False,
        dynamic_top_p: bool = False,
        presence_penalty: float = 0.0,
        frequency_penalty: float = 0.0
):
    """
    使用训练好的模型生成文本 - 集成多种高级策略
    """
    try:
        print("🔄 正在加载模型和 tokenizer...")

        # 检查模型和 tokenizer 是否存在
        if not os.path.exists(BEST_MODEL_PATH):
            raise FileNotFoundError(f"模型文件不存在: {BEST_MODEL_PATH}")
        if not os.path.exists("tokenizer.json"):
            raise FileNotFoundError("Tokenizer 文件不存在，请先运行训练或 tokenizer 训练流程")

        tokenizer = Tokenizer.from_file("tokenizer.json")
        vocab_size = tokenizer.get_vocab_size()
        print(f"✅ Tokenizer 加载成功，词汇表大小: {vocab_size}")

        # 模型初始化 - 使用与模型文件匹配的参数
        model = GPTLikeLM(
            vocab_size=vocab_size,
            d_model=D_MODEL,
            nhead=NHEAD,
            num_layers=NUM_LAYERS,
            dim_feedforward=DIM_FEEDFORWARD,
            dropout=DROPOUT,
            max_len=MAX_LENGTH
        ).to(device)

        print("🔄 正在加载模型权重...")
        checkpoint = torch.load(BEST_MODEL_PATH, map_location=device, weights_only=True)
        model.load_state_dict(checkpoint['model_state_dict'])
        model.eval()
        print("✅ 模型加载成功")

        # 获取特殊 token ID
        sos_id = tokenizer.token_to_id("<SOS>")
        eos_id = tokenizer.token_to_id("<EOS>")
        pad_id = tokenizer.token_to_id("<PAD>")

        if sos_id is None or eos_id is None or pad_id is None:
            raise ValueError("Tokenizer 中缺少必要的特殊 token")

        # 编码 prompt
        if prompt.strip():
            input_ids = tokenizer.encode(prompt).ids
            print(f"📝 Prompt 编码: {len(input_ids)} tokens")
        else:
            input_ids = [sos_id]

        input_ids = torch.tensor([input_ids], dtype=torch.long).to(device)
        generated = input_ids.clone()

        print(f"📝 起始 Prompt: '{prompt}'")
        print("⏳ 生成中...")

        for step in range(max_new_tokens):
            # 使用 MAX_LENGTH 而不是 SEQ_LEN
            if generated.size(1) >= MAX_LENGTH:
                generated = generated[:, -MAX_LENGTH + 1:]

            try:
                outputs = model(generated)
                next_token_logits = outputs[:, -1, :]
            except RuntimeError as e:
                if "out of memory" in str(e):
                    torch.cuda.empty_cache()
                    raise RuntimeError("显存不足，请减少 max_new_tokens 或降低 temperature")
                else:
                    raise e

            # 动态调整温度和top_p
            current_temperature = temperature
            current_top_p = top_p
            if dynamic_temperature:
                current_temperature = max(0.7, 0.7 + 0.5 * (step / max_new_tokens))
            if dynamic_top_p:
                current_top_p = min(0.95, 0.8 + 0.15 * (step / max_new_tokens))

            next_token_logits = next_token_logits / current_temperature

            # 修复重复惩罚逻辑（HuggingFace风格）
            if repetition_penalty != 1.0:
                score = next_token_logits[0].clone()
                for token in set(generated[0].tolist()):
                    if score[token] < 0:
                        score[token] *= repetition_penalty
                    else:
                        score[token] /= repetition_penalty
                next_token_logits = score.unsqueeze(0)

            # 频率和存在惩罚（OpenAI风格）
            if presence_penalty != 0.0 or frequency_penalty != 0.0:
                for token in set(generated[0].tolist()):
                    count = (generated[0] == token).sum().item()
                    next_token_logits[0, token] -= presence_penalty + frequency_penalty * count

            # N-gram重复惩罚
            if no_repeat_ngram_size > 0 and generated.size(1) >= no_repeat_ngram_size:
                for i in range(len(generated[0]) - no_repeat_ngram_size + 1):
                    ngram = tuple(generated[0][i:i + no_repeat_ngram_size].tolist())
                    if len(ngram) == no_repeat_ngram_size:
                        next_token_logits[0, ngram[-1]] = -float('inf')

            # Top-k 过滤
            if top_k > 0:
                top_k = min(top_k, next_token_logits.size(-1))
                indices_to_remove = next_token_logits < torch.topk(next_token_logits, top_k)[0][..., -1, None]
                next_token_logits = next_token_logits.masked_fill(indices_to_remove, -float('inf'))

            # Top-p (nucleus) 过滤
            if top_p < 1.0:
                sorted_logits, sorted_indices = torch.sort(next_token_logits[0], descending=True)
                cumulative_probs = torch.cumsum(F.softmax(sorted_logits, dim=-1), dim=-1)

                sorted_indices_to_remove = cumulative_probs > current_top_p
                sorted_indices_to_remove[..., 1:] = sorted_indices_to_remove[..., :-1].clone()
                sorted_indices_to_remove[..., 0] = 0

                indices_to_remove = sorted_indices[sorted_indices_to_remove]
                next_token_logits[0, indices_to_remove] = -float('inf')

            # 计算概率并采样
            probs = F.softmax(next_token_logits, dim=-1)

            # 检查是否有有效概率
            if torch.isnan(probs).any() or torch.isinf(probs).any() or (probs <= 0).all():
                # 如果所有logits都被抑制，使用均匀分布的最后几个token
                valid_logits = next_token_logits.clone()
                # 找到非-inf的logits
                finite_mask = torch.isfinite(valid_logits)
                if not finite_mask.any():
                    # 如果全部都是-inf，重置为原始logits的最后几个
                    valid_logits = torch.zeros_like(valid_logits)
                    # 选择最后10个token作为候选
                    valid_logits[0, -10:] = 1.0
                else:
                    valid_logits = torch.where(finite_mask, valid_logits, torch.tensor(-1e9))

                probs = F.softmax(valid_logits, dim=-1)

            next_token = torch.multinomial(probs, num_samples=1)

            # 如果生成了EOS token，提前结束
            if next_token.item() == eos_id:
                print(f"✅ 检测到EOS token，提前结束生成")
                break

            generated = torch.cat([generated, next_token], dim=1)

        # 解码输出（跳过特殊 token）
        output_ids = generated[0].tolist()
        if output_ids and output_ids[0] == sos_id:
            output_ids = output_ids[1:]
        clean_ids = []
        for tid in output_ids:
            if tid in (eos_id, pad_id):
                break
            clean_ids.append(tid)

        result = tokenizer.decode(clean_ids, skip_special_tokens=True)
        result = result.replace(" ", "")  # 删除所有空格

        print(f"\n✅ 生成完成，总长度: {len(result)} 字符")
        print("=" * 60)
        print(result[:500] + "..." if len(result) > 500 else result)  # 只打印前500字符
        print("=" * 60)

        def split_sentences_smart(text):
            sentences = []
            current = []
            in_quote = False
            quote_end = False
            i = 0
            while i < len(text):
                char = text[i]
                current.append(char)

                if char == '“' and not in_quote:
                    in_quote = True
                elif char == '”' and in_quote and not quote_end:
                    in_quote = False
                elif char == '”' and in_quote and quote_end:
                    in_quote = False
                    quote_end = False
                    sentence = ''.join(current).strip()
                    if sentence:
                        sentences.append(sentence)
                    current = []
                elif char in '。？！' and not in_quote:
                    sentence = ''.join(current).strip()
                    if sentence:
                        sentences.append(sentence)
                    current = []
                elif char in '。？！' and in_quote:
                    quote_end = True

                i += 1
            if current:
                last_part = ''.join(current).strip()
                if last_part:
                    sentences.append(last_part)

            return sentences

        result = split_sentences_smart(result)
        sentences = ''
        for id, sent in enumerate(result):
            if id == len(result) - 1:
                sentences += sent
            else:
                sentences += (sent + "\n")

        return sentences + "..."

    except Exception as e:
        print(f"❌ 生成过程中发生错误: {str(e)}")
        import traceback
        traceback.print_exc()
        raise e  # 重新抛出异常，让FastAPI捕获


# ================================
# 狗识别预测函数
# ================================
def preprocess_image(image_data):
    """将base64图像数据转换为模型输入张量"""
    try:
        # 解码base64图像
        if image_data.startswith('data:image'):
            # 移除data URL前缀
            header, encoded = image_data.split(',', 1)
            image_bytes = base64.b64decode(encoded)
        else:
            image_bytes = base64.b64decode(image_data)

        # 打开图像
        image = Image.open(io.BytesIO(image_bytes)).convert("RGB")

        # 应用预处理
        transform = get_transform()
        image_tensor = transform(image).unsqueeze(0)  # 添加批次维度

        return image_tensor.to(device)
    except Exception as e:
        raise ValueError(f"图像预处理失败: {str(e)}")


def predict_dog_breed(image_tensor):
    """对单张图像进行预测"""
    global dog_model, dog_class_names

    if dog_model is None or len(dog_class_names) == 0:
        raise RuntimeError("模型未正确加载")

    try:
        with torch.no_grad():
            dog_model.eval()
            outputs = dog_model(image_tensor)
            probabilities = torch.nn.functional.softmax(outputs, dim=1)

            # 获取最高概率的类别
            confidence, pred_class = torch.max(probabilities, 1)
            predicted_class_idx = pred_class.item()
            confidence_score = confidence.item()

            # 获取类别名
            if predicted_class_idx < len(dog_class_names):
                breed = dog_class_names[predicted_class_idx]
            else:
                breed = "未知品种"
                confidence_score = 0.0

            # 转换置信度为百分比
            confidence_percent = confidence_score * 100

            return breed, confidence_percent

    except Exception as e:
        raise RuntimeError(f"预测失败: {str(e)}")


# FastAPI 实例
app = FastAPI(title="综合AI服务", description="包含文本生成和狗品种识别的综合AI服务")


# 文本生成请求体模型
class GenerateRequest(BaseModel):
    prompt: str = ""
    max_new_tokens: int = 100
    temperature: float = 1.0
    top_k: int = 50
    top_p: float = 0.95
    repetition_penalty: float = 1.0
    no_repeat_ngram_size: int = 0
    dynamic_temperature: bool = False
    dynamic_top_p: bool = False
    presence_penalty: float = 0.0
    frequency_penalty: float = 0.0


# 文本生成响应体模型
class GenerateResponse(BaseModel):
    success: bool
    generated_text: str
    message: str = None


# 狗识别请求体模型
class DogRecognitionRequest(BaseModel):
    image: str  # base64编码的图像数据


# 狗识别结果模型
class DogRecognitionResult(BaseModel):
    breed: str
    confidence: float


# 狗识别响应体模型
class DogRecognitionResponse(BaseModel):
    success: bool
    result: DogRecognitionResult = None
    message: str = None


# ========== 文本生成接口 ==========
@app.post("/api/sword-text-gen", response_model=GenerateResponse)
async def generate_text(request: GenerateRequest):
    try:
        # 获取生成的文本
        generated_text = generate(
            prompt=request.prompt,
            max_new_tokens=request.max_new_tokens,
            temperature=request.temperature,
            top_k=request.top_k,
            top_p=request.top_p,
            repetition_penalty=request.repetition_penalty,
            no_repeat_ngram_size=request.no_repeat_ngram_size,
            dynamic_temperature=request.dynamic_temperature,
            dynamic_top_p=request.dynamic_top_p,
            presence_penalty=request.presence_penalty,
            frequency_penalty=request.frequency_penalty
        )

        return GenerateResponse(success=True, generated_text=generated_text, message="生成成功！")

    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except RuntimeError as e:
        if "out of memory" in str(e).lower():
            raise HTTPException(status_code=507, detail="显存不足，请减少生成长度")
        else:
            raise HTTPException(status_code=500, detail=f"模型运行错误: {str(e)}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"生成文本失败: {str(e)}")


# ========== 狗品种识别接口 ==========
@app.post("/api/dog-recognition", response_model=DogRecognitionResponse)
async def recognize_dog(request: DogRecognitionRequest):
    try:
        # 预处理图像
        image_tensor = preprocess_image(request.image)

        # 进行预测
        breed, confidence = predict_dog_breed(image_tensor)

        # 返回结果
        result = DogRecognitionResult(
            breed=breed,
            confidence=confidence
        )

        return DogRecognitionResponse(
            success=True,
            result=result,
            message="识别成功！"
        )

    except ValueError as e:
        return DogRecognitionResponse(
            success=False,
            message=f"输入数据错误: {str(e)}"
        )
    except RuntimeError as e:
        return DogRecognitionResponse(
            success=False,
            message=f"识别失败: {str(e)}"
        )
    except Exception as e:
        return DogRecognitionResponse(
            success=False,
            message=f"系统错误: {str(e)}"
        )


# ========== 健康检查接口 ==========
@app.get("/health", response_model=dict)
async def health_check():
    return {"status": "OK", "message": "服务正常运行！"}


if __name__ == "__main__":
    import uvicorn
    import os

    # Render 使用 PORT 环境变量
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)


