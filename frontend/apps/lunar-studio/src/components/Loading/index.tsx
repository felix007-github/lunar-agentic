import React from 'react';
import { WtLoading, type Size } from "@mache-hangar/components/react";
import "./index.scss";

interface LoadingProps {
  size?: Size;
  text?: string;
  style?: React.CSSProperties;
}

const Loading: React.FC<LoadingProps> = ({
  size = "large" as Size,
  style,
  text,
}) => {
  return (
    <div className="loading-box flex" style={style}>
      <WtLoading size={size} text={text}></WtLoading>
    </div>
  );
};

export default Loading;
