// src/pages/DogRecognition/index.js
import React, { useState } from "react";
import {
  Upload, Button, Card, message, Typography, Space, Divider, Spin,
  Result, Row, Col
} from "antd";
import {
  SearchOutlined, ClearOutlined, CameraOutlined
} from "@ant-design/icons";

const { Title, Paragraph } = Typography;

// const API_BASE_URL = process.env.REACT_APP_API_BASE_URL || 'http://localhost:8000';
const API_BASE_URL = "https://api.xizaijianqishu.top";

// 图片上传配置
const uploadProps = {
  name: 'image',
  listType: 'picture-card',
  maxCount: 1,
  showUploadList: false,
  accept: 'image/*',
};

export default function DogRecognition() {
  const [imageUrl, setImageUrl] = useState(null);
  const [loading, setLoading] = useState(false);
  const [recognitionResult, setRecognitionResult] = useState(null);

  // 处理图片上传
  const handleImageUpload = async (file) => {
    const reader = new FileReader();
    reader.onload = (e) => {
      setImageUrl(e.target.result);
      setRecognitionResult(null); // 清除之前的识别结果
    };
    reader.readAsDataURL(file);
    return false; // 阻止自动上传
  };

  // 处理图片识别
  const handleRecognize = async () => {
    if (!imageUrl) {
      message.warning("请先上传一张狗的图片");
      return;
    }

    setLoading(true);
    try {
      // 这里将调用后端图像识别接口
      // 注意：需要将base64图片转换为Blob对象进行上传
      const response = await fetch(`${API_BASE_URL}/api/dog-recognition`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          "Referer": "https://xizaijianqishu.top/dog-recognition",
        },
        body: JSON.stringify({ 
          image: imageUrl
        }),
      });
      
      if (response.ok) {
        const data = await response.json();
        if (data.success) {
          setRecognitionResult(data.result);
          message.success("识别成功！");
        } else {
          message.error(data.message || "识别失败");
        }
      } else {
        // 处理HTTP错误
        try {
          const errorData = await response.json();
          message.error(errorData.message || "识别失败");
        } catch (e) {
          message.error("识别失败");
        }
      }
    } catch (error) {
      console.error("图像识别错误:", error);
      message.error("识别失败，请稍后重试");
    } finally {
      setLoading(false);
    }
  };

  // 清空图片和结果
  const handleClear = () => {
    setImageUrl(null);
    setRecognitionResult(null);
  };

  return (
    <div style={{ padding: "20px" }}>
      <Title level={2} style={{ textAlign: "center", marginBottom: "30px", color: "var(--theme-text)" }}>
        狗图像识别系统
      </Title>

      <Card
        className="card-glow"
        style={{ marginBottom: "20px" }}
        title="上传狗的图片"
      >
        <Row gutter={[24, 24]} align="middle">
          <Col span={12}>
            <Upload
              {...uploadProps}
              beforeUpload={handleImageUpload}
            >
              {imageUrl ? (
                <div>
                  <img
                    src={imageUrl}
                    alt="狗的图片"
                    style={{ width: '100%', height: 'auto', maxHeight: '300px', objectFit: 'contain' }}
                  />
                </div>
              ) : (
                <div style={{ padding: '40px 0', textAlign: 'center' }}>
                  <CameraOutlined style={{ fontSize: '48px', color: '#1890ff' }} />
                  <p style={{ marginTop: '16px', color: 'var(--theme-text)' }}>点击或拖拽上传</p>
                  <p style={{ color: '#8c8c8c', fontSize: '12px' }}>支持 JPG、PNG 等格式</p>
                </div>
              )}
            </Upload>
          </Col>
          
          <Col span={12}>
            <Space direction="vertical" style={{ width: '100%' }}>
              <Paragraph style={{ color: 'var(--theme-text)' }}>
                上传一张狗的图片，系统将自动识别狗的品种。
              </Paragraph>
              
              <Space direction="horizontal" style={{ width: '100%', justifyContent: 'flex-end' }}>
                <Button 
                  icon={<ClearOutlined />} 
                  onClick={handleClear}
                  disabled={!imageUrl}
                >
                  清空
                </Button>
                <Button
                  type="primary"
                  icon={<SearchOutlined />}
                  onClick={handleRecognize}
                  loading={loading}
                  disabled={!imageUrl}
                >
                  开始识别
                </Button>
              </Space>
            </Space>
          </Col>
        </Row>
      </Card>

      {loading ? (
        <Card className="card-glow" style={{ marginBottom: "20px" }}>
          <div style={{ textAlign: "center", padding: "100px" }}>
            <Spin size="large" tip="正在识别狗的信息..." />
          </div>
        </Card>
      ) : recognitionResult ? (
        <Card className="card-glow" title="识别结果">
          <Result
            status="success"
            title="识别完成！"
            subTitle="以下是识别到的狗的信息："
            extra={(
              <div style={{ width: '100%' }}>
                <div style={{ marginBottom: '16px' }}>
                  <strong style={{ color: 'var(--theme-text)' }}>品种：</strong>
                  <span style={{ color: 'var(--theme-text)' }}>{recognitionResult.breed || '未知'}</span>
                </div>
                <div style={{ marginBottom: '16px' }}>
                  <strong style={{ color: 'var(--theme-text)' }}>置信度：</strong>
                  <span style={{ color: 'var(--theme-text)' }}>{(recognitionResult.confidence || 0).toFixed(2)}%</span>
                </div>
              </div>
            )}
          />
        </Card>
      ) : null}

      <Divider />

      <Card className="card-glow">
        <Title level={4} style={{ marginBottom: "10px", color: "var(--theme-text)" }}>使用说明</Title>
        <Paragraph style={{ color: "var(--theme-text)" }}>
          1. 点击或拖拽上传一张清晰的狗的图片<br />
          2. 点击"开始识别"按钮，系统将自动分析图片<br />
          3. 等待几秒钟后，查看识别结果<br />
          4. 可以点击"清空"按钮上传新的图片重新识别
        </Paragraph>
      </Card>
    </div>
  );
}