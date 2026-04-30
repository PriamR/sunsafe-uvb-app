import type { CapacitorConfig } from '@capacitor/cli';

const config: CapacitorConfig = {
  appId: 'com.sunsafe.app',
  appName: 'SunSafe',
  webDir: 'frontend',
  server: {
    // For development: proxy API requests to the FastAPI backend
    // Remove or update this for production builds
    url: 'http://10.0.2.2:8014',
    cleartext: true,
  },
  plugins: {
    LocalNotifications: {
      smallIcon: 'ic_stat_icon',
      iconColor: '#2ec4b6',
    },
  },
  android: {
    allowMixedContent: true,
  },
};

export default config;
