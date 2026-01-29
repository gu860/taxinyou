import React from 'react';
import { exportPost } from '../../api/mockData';
import './PostDetail.css';

// 文章详情组件
const PostDetail = ({ post, onBack }) => {
  const handleExport = async () => {
    try {
      const result = await exportPost(post.id);
      if (result.success) {
        alert('文章导出成功！');
      } else {
        alert('导出失败：' + result.message);
      }
    } catch (error) {
      console.error('Export error:', error);
      alert('导出过程中发生错误');
    }
  };

  return (
    <div className="post-detail card-glow" style={{ padding: 24 }}>
      <div className="post-header" style={{ 
        display: 'flex', 
        justifyContent: 'space-between', 
        marginBottom: 24 
      }}>
        <button onClick={onBack} className="back-button" style={{
          background: 'var(--theme-card-bg)',
          border: '1px solid var(--theme-card-border)',
          color: 'var(--theme-text)',
          padding: '8px 16px',
          borderRadius: 4,
          cursor: 'pointer'
        }}>
          ← 返回列表
        </button>
        <button onClick={handleExport} className="export-button" style={{
          background: 'var(--theme-card-bg)',
          border: '1px solid var(--theme-card-border)',
          color: 'var(--theme-text)',
          padding: '8px 16px',
          borderRadius: 4,
          cursor: 'pointer'
        }}>
          导出文章
        </button>
      </div>
      
      <h1 style={{ 
        marginBottom: 16,
        borderBottom: '2px solid var(--theme-primary)',
        paddingBottom: 8
      }}>{post.title}</h1>
      
      <div className="post-meta" style={{ 
        marginBottom: 24,
        opacity: 0.7,
        fontSize: 14
      }}>
        <span style={{ marginRight: 16 }}>创建时间：{new Date(post.createdAt).toLocaleString()}</span>
        <span>更新时间：{new Date(post.updatedAt).toLocaleString()}</span>
      </div>
      
      <div className="post-content" style={{ lineHeight: 1.8 }}>
        {post.content.split('\n').map((paragraph, index) => (
          <p key={index} style={{ marginBottom: 16 }}>{paragraph}</p>
        ))}
      </div>
      
      {post.tags && post.tags.length > 0 && (
        <div className="post-tags" style={{ marginTop: 24 }}>
          {post.tags.map(tag => (
            <span key={tag} className="tag" style={{
              background: 'var(--theme-card-bg)',
              border: '1px solid var(--theme-card-border)',
              color: 'var(--theme-text)',
              padding: '4px 8px',
              borderRadius: 4,
              marginRight: 8,
              fontSize: 12
            }}>{tag}</span>
          ))}
        </div>
      )}
    </div>
  );
};

export default PostDetail;