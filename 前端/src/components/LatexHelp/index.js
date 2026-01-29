import React from 'react';
import { Modal, Button, Collapse, Tag } from 'antd';

const { Panel } = Collapse;

const LatexHelp = ({ visible, onClose }) => {
  const examples = [
    {
      title: '基本运算',
      examples: [
        { latex: 'a^2 + b^2 = c^2', desc: '上标' },
        { latex: 'x_{n+1} = x_n - \\frac{f(x_n)}{f\'(x_n)}', desc: '下标和分数' },
        { latex: '\\sqrt[3]{x^2 + y^2}', desc: '根号' }
      ]
    },
    {
      title: '希腊字母',
      examples: [
        { latex: '\\alpha, \\beta, \\gamma', desc: '小写希腊字母' },
        { latex: '\\Alpha, \\Beta, \\Gamma', desc: '大写希腊字母' }
      ]
    },
    {
      title: '积分和微分',
      examples: [
        { latex: '\\int_{-\\infty}^{\\infty} e^{-x^2} dx = \\sqrt{\\pi}', desc: '积分' },
        { latex: '\\frac{dy}{dx} = \\lim_{\\Delta x \\to 0} \\frac{\\Delta y}{\\Delta x}', desc: '微分' }
      ]
    },
    {
      title: '矩阵',
      examples: [
        { latex: '\\begin{bmatrix} a & b \\\\ c & d \\end{bmatrix}', desc: '矩阵' },
        { latex: '\\begin{cases} x + y = 1 \\\\ x - y = 0 \\end{cases}', desc: '方程组' }
      ]
    }
  ];

  return (
    <Modal
      title="LaTeX 数学公式帮助"
      open={visible}
      onCancel={onClose}
      footer={[
        <Button key="close" onClick={onClose}>
          关闭
        </Button>
      ]}
      width={800}
    >
      <div>
        <p>使用 <Tag color="blue">$公式$</Tag> 表示行内公式，<Tag color="green">$$公式$$</Tag> 表示块级公式</p>
        
        <Collapse defaultActiveKey={['0']}>
          {examples.map((section, index) => (
            <Panel header={section.title} key={index}>
              {section.examples.map((example, idx) => (
                <div key={idx} style={{ marginBottom: 16 }}>
                  <div><strong>{example.desc}:</strong></div>
                  <div style={{ 
                    background: '#f5f5f5', 
                    padding: '8px 12px', 
                    borderRadius: 4, 
                    margin: '4px 0',
                    fontFamily: 'monospace'
                  }}>
                    {example.latex}
                  </div>
                </div>
              ))}
            </Panel>
          ))}
        </Collapse>
      </div>
    </Modal>
  );
};

export default LatexHelp;