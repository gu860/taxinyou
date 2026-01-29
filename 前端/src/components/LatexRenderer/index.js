import React from 'react';
import Latex from 'react-latex';

const LatexRenderer = ({ content, displayMode = false }) => {
  if (!content) return null;
  
  try {
    return (
      <Latex 
        displayMode={displayMode}
        throwOnError={false}
        macros={{
          "\\RR": "\\mathbb{R}",
          "\\CC": "\\mathbb{C}",
          "\\ZZ": "\\mathbb{Z}",
          "\\NN": "\\mathbb{N}",
          "\\QQ": "\\mathbb{Q}"
        }}
      >
        {displayMode ? `$$${content}$$` : `$${content}$`}
      </Latex>
    );
  } catch (error) {
    console.error('LaTeX rendering error:', error);
    return (
      <span style={{ color: 'red', fontFamily: 'monospace' }}>
        {displayMode ? `$$${content}$$` : `$${content}$`}
      </span>
    );
  }
};

export default LatexRenderer;