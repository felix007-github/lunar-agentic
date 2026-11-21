import type { ThemeConfig } from 'antd';

export const theme: ThemeConfig = {
  token: {
    // 主色
    colorPrimary: '#425ef2',
    // 圆角
    borderRadius: 6,
    // 字体
    fontSize: 14,
    // 其他色彩
    colorSuccess: '#52c41a',
    colorWarning: '#faad14',
    colorError: '#ff4d4f',
    colorInfo: '#9e9e9e',
  },
  components: {
    Button: {
      // 按钮特定配置
      controlHeight: 32,
    },
    Table: {
      // 表格特定配置
      headerBg: '#fafafa',
    },
  },
};
