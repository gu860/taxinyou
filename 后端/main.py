import random

import cv2
import requests
from diffusers import StableDiffusionXLPipeline, AutoencoderKL, UNet2DConditionModel
from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.responses import JSONResponse
from contextlib import asynccontextmanager
from googletrans import Translator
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
from fastapi.middleware.cors import CORSMiddleware
import gc  # ========== 新增：导入垃圾回收模块 ==========
from diffusers import StableDiffusionPipeline, StableDiffusionXLPipeline  # 导入两个Pipeline
from transformers import CLIPTokenizer, CLIPTextModel
import httpx
from fastapi import Depends
from ultralytics import YOLO

# 抑制PyTorch警告
warnings.filterwarnings("ignore", message="enable_nested_tensor is True, but self.use_nested_tensor is False")

# ========== 新增：设置内存优化环境变量 ==========
os.environ['PYTORCH_CUDA_ALLOC_CONF'] = 'max_split_size_mb:128'
os.environ['CUDA_MODULE_LOADING'] = 'LAZY'

# ========== 设备设置 ==========
device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
print(f"Using device: {device}")

# ========== 全局变量（用于存储预加载的模型）==========
text_model = None
tokenizer = None
dog_model = None
dog_class_names = []
pipe = None  # ========== 新增：明确定义pipe全局变量 ==========
sdxl_loaded = False  # ========== 新增：SDXL加载状态标志 ==========

# ========== 模型路径配置 ==========
BEST_MODEL_PATH = './model/optimized_transformer_best_3.3124.pth'
dog_checkpoint_path = './model/cnn_dog_checkpoint.pth'
num_classes = 125

MODEL_ID = "stabilityai/stable-diffusion-xl-base-1.0"
CACHE_DIR = "D:/PythonProject/Pytorch/models/SDXL"

BASE_MODEL_PATH = "model/stable-diffusion-v1-5"

# ================= Coze 配置（直接写死版本） =================
COZE_API_KEY = "pat_sqVlCgwCKv9SgcVgWxmCMGAt0hHUCxnO6yu30AQFzpPHSVjkMHWELiRUflvxzrRs"  # ← 换成你自己的
BOT_ID = "7596688468013924386"  # ⚠️ 中国站：就是这个数字
COZE_API_BASE = "https://api.coze.cn"

yolo = YOLO("./model/yolo/best.pt")


# ========== 模型定义（保持不变）==========
class GPTLikeLM(nn.Module):
    def __init__(self, vocab_size, d_model=512, nhead=8, num_layers=8, dim_feedforward=1024, dropout=0.1,
                 max_len=1024):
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
            norm_first=True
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


class SDXLGenerateRequest(BaseModel):
    prompt: str
    negative_prompt: str = ""
    base_model: str = "stable-diffusion-xl-base-1.0"
    width: int = 512
    height: int = 512
    num_inference_steps: int = 30
    guidance_scale: float = 6.0
    seed: int = -1  # -1 表示随机


class SDXLGenerateResponse(BaseModel):
    success: bool
    image_base64: str = None
    message: str = None


def initialize_dog_model(feature_extract=False):
    model = models.resnet50(weights=ResNet50_Weights.IMAGENET1K_V1)
    if feature_extract:
        for param in model.parameters():
            param.requires_grad = False
    num_ftrs = model.fc.in_features
    model.fc = nn.Sequential(
        nn.Dropout(0.3),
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


# ========== 模型加载函数（仅调用一次）==========
def load_text_model_and_tokenizer():
    global text_model, tokenizer
    print("🔄 正在加载文本生成模型和 tokenizer...")

    if not os.path.exists(BEST_MODEL_PATH):
        raise FileNotFoundError(f"模型文件不存在: {BEST_MODEL_PATH}")
    if not os.path.exists("tokenizer.json"):
        raise FileNotFoundError("Tokenizer 文件不存在: tokenizer.json")

    tokenizer = Tokenizer.from_file("tokenizer.json")
    vocab_size = tokenizer.get_vocab_size()
    print(f"✅ Tokenizer 加载成功，词汇表大小: {vocab_size}")

    # 初始化模型
    D_MODEL = 512
    NHEAD = 8
    NUM_LAYERS = 8
    DIM_FEEDFORWARD = 1024
    MAX_LENGTH = 1024

    text_model = GPTLikeLM(
        vocab_size=vocab_size,
        d_model=D_MODEL,
        nhead=NHEAD,
        num_layers=NUM_LAYERS,
        dim_feedforward=DIM_FEEDFORWARD,
        dropout=0.1,
        max_len=MAX_LENGTH
    ).to(device)

    checkpoint = torch.load(BEST_MODEL_PATH, map_location=device, weights_only=True)
    text_model.load_state_dict(checkpoint['model_state_dict'])
    text_model.eval()
    print("✅ 文本生成模型加载成功")


def load_dog_model_and_classes():
    global dog_model, dog_class_names
    print("🔄 正在加载狗识别模型...")

    if not os.path.exists(dog_checkpoint_path):
        raise FileNotFoundError(f"狗识别模型文件不存在: {dog_checkpoint_path}")

    dog_model = initialize_dog_model(feature_extract=False)
    checkpoint = torch.load(dog_checkpoint_path, map_location=device, weights_only=True)
    dog_model.load_state_dict(checkpoint['state_dict'])
    dog_model = dog_model.to(device)
    dog_model.eval()

    classes_file = 'classes.json'
    if os.path.exists(classes_file):
        with open(classes_file, 'r', encoding='utf-8') as f:
            dog_class_names = json.load(f)
    else:
        train_dir = '../data/classification_data/train'
        if os.path.exists(train_dir):
            import torchvision.datasets as datasets
            train_dataset = datasets.ImageFolder(train_dir)
            dog_class_names = train_dataset.classes
            with open(classes_file, 'w', encoding='utf-8') as f:
                json.dump(dog_class_names, f, ensure_ascii=False)
        else:
            raise FileNotFoundError("无法找到训练数据目录来获取类别名")

    print(f"✅ 狗识别模型加载成功，共有 {len(dog_class_names)} 个类别")


# ========== 修改：添加内存监控函数 ==========
def check_memory():
    """检查GPU内存使用情况"""
    if torch.cuda.is_available():
        allocated = torch.cuda.memory_allocated() / 1024 ** 3
        reserved = torch.cuda.memory_reserved() / 1024 ** 3
        total = torch.cuda.get_device_properties(0).total_memory / 1024 ** 3
        print(f"📊 GPU内存: 已分配 {allocated:.2f} GB, 保留 {reserved:.2f} GB, 总量 {total:.2f} GB")
        return allocated
    return 0


# ========== 修改：按需加载SDXL模型 ==========
def load_sdxl_model_on_demand():
    """按需加载SDXL模型，带内存管理"""
    global pipe, sdxl_loaded

    if sdxl_loaded and pipe is not None:
        print("ℹ️ SDXL模型已加载，直接使用")
        return pipe

    print("🔄 按需加载SDXL模型...")

    # 先清理内存
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    check_memory()

    dtype = torch.float16 if torch.cuda.is_available() else torch.float32

    try:
        # 使用内存优化配置
        pipe = StableDiffusionXLPipeline.from_pretrained(
            MODEL_ID,
            cache_dir=CACHE_DIR,
            torch_dtype=dtype,
            use_safetensors=True,
            variant="fp16" if dtype == torch.float16 else None,
            low_cpu_mem_usage=True,  # 低CPU内存使用
        )

    except torch.cuda.OutOfMemoryError:
        print("💥 标准加载内存不足，尝试8位量化...")
        # 清理内存后重试
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

        # 使用8位量化（大幅减少内存）
        pipe = StableDiffusionXLPipeline.from_pretrained(
            MODEL_ID,
            cache_dir=CACHE_DIR,
            torch_dtype=dtype,
            use_safetensors=True,
            variant="fp16" if dtype == torch.float16 else None,
            load_in_8bit=True,  # 8位量化，内存减少约50%
            low_cpu_mem_usage=True,
        )

    pipe.to(device)

    # 启用内存优化功能
    pipe.enable_attention_slicing()  # 注意力切片
    pipe.enable_vae_slicing()  # VAE切片

    sdxl_loaded = True

    print(f"✅ SDXL按需加载完成")
    check_memory()

    return pipe


# ========== 修改：优化生命周期管理 ==========
@asynccontextmanager
async def lifespan(app: FastAPI):
    """启动时不加载SDXL，按需加载"""
    try:
        print("🚀 启动应用（按需加载SDXL）...")

        # 1. 先加载小模型
        print("1. 加载文本模型...")
        load_text_model_and_tokenizer()

        # 清理内存
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

        # 2. 加载狗识别模型
        print("2. 加载狗识别模型...")
        load_dog_model_and_classes()

        # 再次清理内存
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

        print("⚠️ SDXL模型将在首次请求时按需加载")
        print("✅ 小模型加载完成，应用已启动")

    except Exception as e:
        print(f"❌ 启动失败: {e}")
        raise e
    yield

    # 关闭时清理（可选）
    print("🛑 服务关闭，释放资源...")
    cleanup_models()


def cleanup_models():
    """清理所有模型释放内存"""
    global pipe, text_model, dog_model, sdxl_loaded

    # 清理SDXL
    if pipe is not None:
        del pipe
        pipe = None

    # 清理其他模型
    if text_model is not None:
        text_model = None

    if dog_model is not None:
        dog_model = None

    sdxl_loaded = False

    # 强制垃圾回收
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
        print("✅ GPU内存已释放")


# ========== FastAPI 实例（使用 lifespan）==========
app = FastAPI(
    title="综合AI服务",
    description="包含文本生成和狗品种识别的综合AI服务",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://localhost:5173",
        "https://xizaijianqishu.top",
        "https://taxinyou.pages.dev",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ========== 优化后的生成函数（保持不变）==========
@torch.no_grad()
def generate_fast(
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
    """使用已加载的全局模型进行生成"""
    global text_model, tokenizer

    if text_model is None or tokenizer is None:
        raise RuntimeError("文本生成模型未加载")

    # 获取特殊 token ID
    sos_id = tokenizer.token_to_id("<SOS>")
    eos_id = tokenizer.token_to_id("<EOS>")
    pad_id = tokenizer.token_to_id("<PAD>")

    if sos_id is None or eos_id is None or pad_id is None:
        raise ValueError("Tokenizer 中缺少必要的特殊 token")

    # 编码 prompt
    if prompt.strip():
        input_ids = tokenizer.encode(prompt).ids
    else:
        input_ids = [sos_id]

    input_ids = torch.tensor([input_ids], dtype=torch.long).to(device)
    generated = input_ids.clone()

    MAX_LENGTH = 1024

    for step in range(max_new_tokens):
        if generated.size(1) >= MAX_LENGTH:
            generated = generated[:, -MAX_LENGTH + 1:]

        outputs = text_model(generated)
        next_token_logits = outputs[:, -1, :]

        # === 以下逻辑与原 generate 函数一致（略作简化）===
        current_temperature = temperature
        current_top_p = top_p
        if dynamic_temperature:
            current_temperature = max(0.7, 0.7 + 0.5 * (step / max_new_tokens))
        if dynamic_top_p:
            current_top_p = min(0.95, 0.8 + 0.15 * (step / max_new_tokens))

        next_token_logits = next_token_logits / current_temperature

        # Repetition penalty
        if repetition_penalty != 1.0:
            score = next_token_logits[0].clone()
            for token in set(generated[0].tolist()):
                if score[token] < 0:
                    score[token] *= repetition_penalty
                else:
                    score[token] /= repetition_penalty
            next_token_logits = score.unsqueeze(0)

        # Presence & frequency penalty
        if presence_penalty != 0.0 or frequency_penalty != 0.0:
            for token in set(generated[0].tolist()):
                count = (generated[0] == token).sum().item()
                next_token_logits[0, token] -= presence_penalty + frequency_penalty * count

        # No repeat n-gram
        if no_repeat_ngram_size > 0 and generated.size(1) >= no_repeat_ngram_size:
            for i in range(len(generated[0]) - no_repeat_ngram_size + 1):
                ngram = tuple(generated[0][i:i + no_repeat_ngram_size].tolist())
                if len(ngram) == no_repeat_ngram_size:
                    next_token_logits[0, ngram[-1]] = -float('inf')

        # Top-k
        if top_k > 0:
            top_k = min(top_k, next_token_logits.size(-1))
            indices_to_remove = next_token_logits < torch.topk(next_token_logits, top_k)[0][..., -1, None]
            next_token_logits = next_token_logits.masked_fill(indices_to_remove, -float('inf'))

        # Top-p
        if top_p < 1.0:
            sorted_logits, sorted_indices = torch.sort(next_token_logits[0], descending=True)
            cumulative_probs = torch.cumsum(F.softmax(sorted_logits, dim=-1), dim=-1)
            sorted_indices_to_remove = cumulative_probs > current_top_p
            sorted_indices_to_remove[..., 1:] = sorted_indices_to_remove[..., :-1].clone()
            sorted_indices_to_remove[..., 0] = 0
            indices_to_remove = sorted_indices[sorted_indices_to_remove]
            next_token_logits[0, indices_to_remove] = -float('inf')

        probs = F.softmax(next_token_logits, dim=-1)
        if torch.isnan(probs).any() or torch.isinf(probs).any() or (probs <= 0).all():
            valid_logits = torch.where(torch.isfinite(next_token_logits), next_token_logits, torch.tensor(-1e9))
            probs = F.softmax(valid_logits, dim=-1)

        next_token = torch.multinomial(probs, num_samples=1)

        if next_token.item() == eos_id:
            break

        generated = torch.cat([generated, next_token], dim=1)

    # 解码
    output_ids = generated[0].tolist()
    if output_ids and output_ids[0] == sos_id:
        output_ids = output_ids[1:]
    clean_ids = []
    for tid in output_ids:
        if tid in (eos_id, pad_id):
            break
        clean_ids.append(tid)

    result = tokenizer.decode(clean_ids, skip_special_tokens=True).replace(" ", "")

    # 句子分割逻辑（保留）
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
            elif char in '。？！.' and not in_quote:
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
    for idx, sent in enumerate(result):
        if idx == len(result) - 1:
            sentences += sent
        else:
            sentences += (sent + "\n")
    return sentences + "..."


# ========== 图像预处理和预测（使用全局 dog_model）==========
def preprocess_image(image_data):
    try:
        if image_data.startswith('data:image'):
            header, encoded = image_data.split(',', 1)
            image_bytes = base64.b64decode(encoded)
        else:
            image_bytes = base64.b64decode(image_data)
        image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        transform = get_transform()
        image_tensor = transform(image).unsqueeze(0)
        return image_tensor.to(device)
    except Exception as e:
        raise ValueError(f"图像预处理失败: {str(e)}")


# ===== 工具函数：PIL → OpenCV =====
def pil_to_cv2(img: Image.Image):
    return cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)

def predict_dog_breed_fast(image_tensor):
    global dog_model, dog_class_names
    if dog_model is None or len(dog_class_names) == 0:
        raise RuntimeError("狗识别模型未加载")

    with torch.no_grad():
        dog_model.eval()
        outputs = dog_model(image_tensor)
        probabilities = torch.nn.functional.softmax(outputs, dim=1)
        confidence, pred_class = torch.max(probabilities, 1)
        predicted_class_idx = pred_class.item()
        confidence_score = confidence.item()

        breed = dog_class_names[predicted_class_idx] if predicted_class_idx < len(dog_class_names) else "未知品种"
        return breed, confidence_score * 100


# ================= 翻译函数 =================
def translate_to_en(text: str) -> str:
    try:
        return Translator().translate(text, dest="en").text
    except:
        return text


# ================= 修改：优化图片生成函数 =================
def load_sd_model_on_demand():
    dtype = torch.float16 if torch.cuda.is_available() else torch.float32
    tokenizer = CLIPTokenizer.from_pretrained(BASE_MODEL_PATH, subfolder="tokenizer")
    text_encoder = CLIPTextModel.from_pretrained(
        BASE_MODEL_PATH, subfolder="text_encoder", torch_dtype=dtype
    ).to(device)
    vae = AutoencoderKL.from_pretrained(
        BASE_MODEL_PATH, subfolder="vae", torch_dtype=dtype
    ).to(device)
    unet = UNet2DConditionModel.from_pretrained(
        BASE_MODEL_PATH, subfolder="unet", torch_dtype=dtype
    ).to(device)
    pipe = StableDiffusionPipeline.from_pretrained(
        BASE_MODEL_PATH,
        vae=vae,
        text_encoder=text_encoder,
        tokenizer=tokenizer,
        unet=unet,
        safety_checker=None,
        feature_extractor=None,
        requires_safety_checker=False,
        torch_dtype=dtype,
    ).to(device)
    return pipe


async def generate_sdxl_image(req: SDXLGenerateRequest) -> str:
    global pipe, sdxl_loaded

    if not sdxl_loaded or pipe is None:
        if req.base_model == "stable-diffusion-xl-base-1.0":
            pipe = load_sdxl_model_on_demand()
            print("选择SD XL 模型生成")
        elif req.base_model == "stable-diffusion-v1.5":
            pipe = load_sd_model_on_demand()
            print("选择SD模型生成")

    # 翻译 prompt
    prompt_en = translate_to_en(req.prompt)
    print(f"🎨 生成图像: {prompt_en[:50]}... [{req.width}x{req.height}]")

    # 随机种子
    seed_val = req.seed if req.seed >= 0 else random.randint(0, 2 ** 32 - 1)
    generator = torch.Generator(device).manual_seed(seed_val)

    # 生成前清理内存
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    try:
        # 生成图片
        with torch.no_grad():
            output = pipe(
                prompt=prompt_en,
                negative_prompt=req.negative_prompt,
                height=req.height,
                width=req.width,
                num_inference_steps=req.num_inference_steps,
                guidance_scale=req.guidance_scale,
                generator=generator,
            )
        image: Image.Image = output.images[0]

        # 生成后清理内存
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    except torch.cuda.OutOfMemoryError:
        print("💥 生成时内存不足，尝试降低参数重试...")

        # 清理内存
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

        # 降低参数重试
        with torch.no_grad():
            output = pipe(
                prompt=prompt_en,
                negative_prompt=req.negative_prompt,
                height=512,  # 强制使用512x512
                width=512,
                num_inference_steps=20,  # 减少步数
                guidance_scale=req.guidance_scale,
                generator=generator,
            )
        image: Image.Image = output.images[0]

    # 转 base64
    buffered = io.BytesIO()
    image.save(buffered, format="PNG")
    img_str = base64.b64encode(buffered.getvalue()).decode("utf-8")

    print(f"✅ 生成完成，图片大小: {len(img_str) // 1024}KB")
    return img_str


# ========== Pydantic Models（保持不变）==========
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


class GenerateResponse(BaseModel):
    success: bool
    generated_text: str
    message: str = None


class DogRecognitionRequest(BaseModel):
    image: str


class DogRecognitionResult(BaseModel):
    breed: str
    confidence: float


class DogRecognitionResponse(BaseModel):
    success: bool
    result: DogRecognitionResult = None
    message: str = None


# ========== API Endpoints（调用快速版本）==========
@app.post("/api/sword-text-gen", response_model=GenerateResponse)
async def generate_text(request: GenerateRequest):
    try:
        generated_text = generate_fast(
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
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"生成失败: {str(e)}")


@app.post("/api/dog-recognition", response_model=DogRecognitionResponse)
async def recognize_dog(request: DogRecognitionRequest):
    try:
        image_tensor = preprocess_image(request.image)
        breed, confidence = predict_dog_breed_fast(image_tensor)
        result = DogRecognitionResult(breed=breed, confidence=confidence)
        return DogRecognitionResponse(success=True, result=result, message="识别成功！")
    except ValueError as e:
        return DogRecognitionResponse(success=False, message=f"输入错误: {str(e)}")
    except Exception as e:
        return DogRecognitionResponse(success=False, message=f"识别失败: {str(e)}")


# ================= API 路由 =================
@app.post("/api/image-generate", response_model=SDXLGenerateResponse)
async def sdxl_generate(request: SDXLGenerateRequest):
    try:
        print(f"📨 收到图片生成请求: {request.prompt[:50]}...")
        img_base64 = await generate_sdxl_image(request)
        return SDXLGenerateResponse(success=True, image_base64=img_base64, message="生成成功")
    except Exception as e:
        print(f"❌ SDXL生成失败: {e}")
        return SDXLGenerateResponse(success=False, message=f"生成失败: {str(e)}")


@app.post("/api/detect-husky")
async def detect_husky(image:UploadFile=File(...)):
    try:
        # 读取图片
        contents = await image.read()
        pil_image = Image.open(io.BytesIO(contents)).convert("RGB")
        cv_image = pil_to_cv2(pil_image)

        # YOLO 推理
        results = yolo(cv_image, conf=0.85)

        detection_results = []
        idx = 0

        for r in results:
            if r.boxes is None:
                continue

            for box in r.boxes:
                x1, y1, x2, y2 = box.xyxy[0].tolist()
                confidence = float(box.conf[0])
                class_id = int(box.cls[0])
                class_name = yolo.names[class_id]

                # bbox 转为 [x, y, w, h]
                bbox = [
                    int(x1),
                    int(y1),
                    int(x2 - x1),
                    int(y2 - y1)
                ]

                detection_results.append({
                    "id": idx,
                    "className": class_name,
                    "confidence": confidence,
                    "bbox": bbox
                })
                idx += 1

        return {
            "success": True,
            "message": "检测完成！",
            "data": {
                "detectionResults": detection_results
            }
        }

    except Exception as e:
        return {
            "success": False,
            "message": str(e)
        }

@app.get("/health")
async def health_check():
    return {
        "status": "OK",
        "text_model_loaded": text_model is not None,
        "dog_model_loaded": dog_model is not None,
        "sdxl_loaded": sdxl_loaded,
        "device": str(device)
    }


# ========== 新增：内存监控端点 ==========
@app.get("/api/memory")
async def memory_status():
    if torch.cuda.is_available():
        allocated = torch.cuda.memory_allocated() / 1024 ** 3
        reserved = torch.cuda.memory_reserved() / 1024 ** 3
        total = torch.cuda.get_device_properties(0).total_memory / 1024 ** 3
        return {
            "allocated_gb": round(allocated, 2),
            "reserved_gb": round(reserved, 2),
            "total_gb": round(total, 2),
            "free_gb": round(total - allocated, 2),
            "models_loaded": {
                "text": text_model is not None,
                "dog": dog_model is not None,
                "sdxl": sdxl_loaded
            }
        }
    return {"cuda_available": False}


# ========== 启动配置（保持 host=0.0.0.0）==========
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)