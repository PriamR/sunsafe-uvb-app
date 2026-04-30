#include <Wire.h>

// RTC Configuration
#define RTC_ADDRESS 0x68
#define SDA_PIN 7
#define SCL_PIN 6

// DHT12 Configuration
#define DHT_PIN 3

// KY-018 Photoresistor Configuration
#define LIGHT_PIN 4

// UV Sensor Configuration
#define UV_PIN 40

// Wearable logging configuration
#define READ_INTERVAL_MS 10000UL
#define CALIBRATION_WINDOW_MS 300000UL

const char SENSOR_ID[] = "wearable-uv-01";
const bool VERBOSE_BOOT = false;

// Vitamin D Calculation Parameters
#define SKIN_TYPE 3  // 1=Very Fair, 2=Fair, 3=Medium, 4=Olive, 5=Brown, 6=Dark
#define SKIN_EXPOSURE_PERCENT 25  // % of body exposed (face+arms+hands ≈ 25%)

// Skin type factors for vitamin D production (Fitzpatrick scale)
const float skinTypeFactors[] = {1.0, 0.85, 0.70, 0.50, 0.30, 0.15};

// Tracking variables
float maxTemp = -999;
float minTemp = 999;
float maxHumidity = -999;
float minHumidity = 999;
int maxLight = -1;
int minLight = 9999;
float maxUV = -1;
float minUV = 9999;
int readingCount = 0;

// Vitamin D tracking
float cumulativeVitaminD = 0.0;  // Total IU accumulated this session
float cumulativeSED = 0.0;       // Standard Erythema Dose (sunburn risk)
unsigned long sessionStartTime = 0;
unsigned long lastReadTime = 0;

void setup() {
  Serial.begin(115200);
  delay(1000);
  
  // Initialize I2C for RTC
  Wire.begin(SDA_PIN, SCL_PIN);
  Wire.setClock(100000);
  
  // Initialize DHT12
  pinMode(DHT_PIN, INPUT);
  
  // Initialize Light Sensor
  pinMode(LIGHT_PIN, INPUT);
  
  // Initialize UV Sensor
  pinMode(UV_PIN, INPUT);
  analogSetAttenuation(ADC_11db);  // Full 0-3.3V range
  
  // Check RTC
  Wire.beginTransmission(RTC_ADDRESS);
  byte error = Wire.endTransmission();

  if (VERBOSE_BOOT) {
    Serial.println("\n========================================");
    Serial.println("  Environmental Logger with UV & Vitamin D");
    Serial.println("  CSV wearable sensor logger");
    Serial.println("========================================");

    if (error == 0) {
      Serial.println("RTC found");
    } else {
      Serial.print("RTC not found. Error: ");
      Serial.println(error);
    }

    Serial.println("Commands: S=set RTC, I=init RTC, R=summary, V=reset session");
  }
  
  sessionStartTime = millis();
  lastReadTime = millis();

  printCsvHeader();
}

void loop() {
  // Check for commands
  if (Serial.available()) {
    char cmd = Serial.read();
    if (cmd == 'S' || cmd == 's') {
      setRTCTime();
    } else if (cmd == 'I' || cmd == 'i') {
      initializeRTC();
    } else if (cmd == 'R' || cmd == 'r') {
      showSummary();
    } else if (cmd == 'V' || cmd == 'v') {
      resetVitaminDSession();
    }
    while(Serial.available()) Serial.read();
  }

  unsigned long currentTime = millis();
  if (currentTime - lastReadTime < READ_INTERVAL_MS) {
    delay(25);
    return;
  }

  float deltaMinutes = (currentTime - lastReadTime) / 60000.0;
  lastReadTime = currentTime;

  String timestampUtc = readRTCTimestampUtc();
  if (timestampUtc.length() == 0) {
    return;
  }
  
  // Read Light sensor
  int lightRaw = analogRead(LIGHT_PIN);
  int lightValue = 4095 - lightRaw;
  
  // Read UV sensor
  float uvVoltage = readUVSensor();
  float uvIndex = calculateUVIndex(uvVoltage);
  float uvbIntensity = calculateUVB(uvIndex);

  bool calibrating = (currentTime - sessionStartTime) < CALIBRATION_WINDOW_MS;
  
  // Calculate vitamin D production
  float vitaminDRate = calculateVitaminDRate(uvbIntensity);  // IU/minute
  float vitaminDThisReading = vitaminDRate * deltaMinutes;
  cumulativeVitaminD += vitaminDThisReading;
  
  // Calculate Standard Erythema Dose (sunburn risk)
  float sedRate = calculateSEDRate(uvIndex);
  cumulativeSED += sedRate * deltaMinutes;
  
  // Read DHT12 sensor
  float temp, humidity;
  bool sensorOK = readDHT12(&temp, &humidity);

  readingCount++;
  if (lightValue > maxLight) maxLight = lightValue;
  if (lightValue < minLight) minLight = lightValue;
  if (uvIndex > maxUV) maxUV = uvIndex;
  if (uvIndex < minUV) minUV = uvIndex;

  if (sensorOK) {
    if (temp > maxTemp) maxTemp = temp;
    if (temp < minTemp) minTemp = temp;
    if (humidity > maxHumidity) maxHumidity = humidity;
    if (humidity < minHumidity) minHumidity = humidity;
  }

  String sensorStatus = inferSensorStatus(lightValue, uvIndex, calibrating);
  String notes = inferNotes(timestampUtc, lightValue, uvIndex, sensorStatus);
  if (!sensorOK) {
    notes += " temp humidity unavailable";
  }

  emitCsvRow(timestampUtc, uvIndex, sensorOK, temp, humidity, sensorStatus, notes);
}

float readUVSensor() {
  // Read analog value and convert to voltage
  int rawValue = analogRead(UV_PIN);
  float voltage = (rawValue / 4095.0) * 3.3;  // Convert to voltage (0-3.3V)
  return voltage;
}

float calculateUVIndex(float voltage) {
  // Dollatek UV sensor typically outputs 0-1V for UV index 0-10
  // Adjust this calibration based on your specific sensor
  // Most UV sensors: 0.1V per UV index unit
  float uvIndex = voltage * 10.0;  // Simple linear conversion
  
  if (uvIndex < 0) uvIndex = 0;
  if (uvIndex > 14) uvIndex = 14;

  return round(uvIndex * 20.0) / 20.0;
}

float calculateUVB(float uvIndex) {
  // UVB typically represents 5% of total UV reaching ground
  // UV Index is based on erythemally weighted UV
  // Convert UV Index to UVB intensity (mW/cm²)
  // UV Index 1 ≈ 25 mW/m² erythemally weighted
  float totalUV = uvIndex * 0.025;  // W/m²
  float uvbIntensity = totalUV * 0.05;  // UVB is ~5% of total
  
  return uvbIntensity * 1000;  // Convert to mW/m²
}

float calculateVitaminDRate(float uvbIntensity) {
  // Vitamin D production formula:
  // IU/min = UVB_intensity × Skin_Area × Skin_Type_Factor × Production_Efficiency
  
  // Constants:
  // - 1 MED (Minimal Erythema Dose) ≈ 210 mJ/cm² UVB
  // - 1 MED exposure produces ~10,000-20,000 IU vitamin D (we use 15,000 IU)
  // - Production efficiency varies by skin type
  
  float skinFactor = skinTypeFactors[SKIN_TYPE - 1];
  float exposureFactor = SKIN_EXPOSURE_PERCENT / 100.0;
  
  // Calculate vitamin D production rate
  // Using: 1 mW/m² UVB for 10 min ≈ 100 IU for full body, Type I skin
  float baseProductionRate = uvbIntensity * 0.1;  // Base rate for 100% Type I skin
  float vitaminDRate = baseProductionRate * skinFactor * exposureFactor;
  
  return vitaminDRate;  // IU per minute
}

float calculateSEDRate(float uvIndex) {
  // Standard Erythema Dose (SED) calculation
  // 1 SED = 100 J/m² erythemally weighted UV
  // UV Index 1 for 60 minutes ≈ 1.5 SED
  // Safe daily limit: ~3-4 SED (varies by skin type)
  
  float sedPerMinute = (uvIndex / 60.0) * 0.025;  // SED per minute
  return sedPerMinute;
}

String getConditions(int light, float temp, float humidity, float uvIndex, float sed) {
  String conditions = "";
  
  // Light condition
  if (light < 500) conditions += "Dark ";
  else if (light < 2000) conditions += "Dim ";
  else if (light < 3500) conditions += "Bright ";
  else conditions += "VeryBright ";
  
  // Temperature condition
  if (temp > 30) conditions += "Hot ";
  else if (temp < 15) conditions += "Cold ";
  else conditions += "Warm ";
  
  // Humidity condition
  if (humidity > 70) conditions += "Humid ";
  else if (humidity < 30) conditions += "Dry ";
  else conditions += "OK ";
  
  // UV Index condition
  if (uvIndex < 3) conditions += "LowUV ";
  else if (uvIndex < 6) conditions += "ModUV ";
  else if (uvIndex < 8) conditions += "HighUV ";
  else if (uvIndex < 11) conditions += "VeryHighUV ";
  else conditions += "ExtremeUV ";
  
  // SED warning
  if (sed > 2.0) conditions += "⚠️BURN";
  else if (sed > 1.0) conditions += "⚠️Risk";
  
  return conditions;
}

void printCsvHeader() {
  Serial.println("timestamp_utc,sensor_id,uv_index,device_temperature_c,relative_humidity_pct,sensor_status,notes");
}

void emitCsvRow(String timestampUtc, float uvIndex, bool sensorOK, float temperature, float humidity, String sensorStatus, String notes) {
  Serial.print(timestampUtc);
  Serial.print(",");
  Serial.print(SENSOR_ID);
  Serial.print(",");
  Serial.print(uvIndex, 2);
  Serial.print(",");
  if (sensorOK) {
    Serial.print(temperature, 1);
  }
  Serial.print(",");
  if (sensorOK) {
    Serial.print(humidity, 1);
  }
  Serial.print(",");
  Serial.print(sensorStatus);
  Serial.print(",");
  Serial.println(notes);
}

String inferSensorStatus(int lightValue, float uvIndex, bool calibrating) {
  if (calibrating) {
    return "calibrating";
  }
  if (uvIndex < 0.15 && lightValue < 1200) {
    return "covered";
  }
  return "ok";
}

String inferNotes(String timestampUtc, int lightValue, float uvIndex, String sensorStatus) {
  int hourUtc = 12;
  if (timestampUtc.length() >= 13) {
    hourUtc = timestampUtc.substring(11, 13).toInt();
  }

  if (sensorStatus == "calibrating") {
    return "calibrating";
  }
  if (hourUtc < 6 || hourUtc >= 23) {
    return "off-body overnight";
  }
  if (sensorStatus == "covered") {
    return "covered under clothing";
  }
  if (uvIndex < 0.15 && lightValue < 700) {
    return "indoors office";
  }
  if (hourUtc >= 7 && hourUtc < 9 && uvIndex >= 0.3) {
    return "morning commute";
  }
  if (hourUtc >= 12 && hourUtc < 14 && uvIndex >= 0.8) {
    return "lunchtime walk";
  }
  if (hourUtc >= 17 && hourUtc < 19 && uvIndex >= 0.3) {
    return "evening commute";
  }
  if (uvIndex >= 3.0) {
    return "outdoor activity";
  }
  if (lightValue > 2500) {
    return "bright outdoor exposure";
  }
  return "indoors office";
}

String readRTCTimestampUtc() {
  Wire.beginTransmission(RTC_ADDRESS);
  Wire.write(0x00);
  byte error = Wire.endTransmission();
  
  if (error != 0) {
    return "";
  }
  
  Wire.requestFrom(RTC_ADDRESS, 7);
  
  if (Wire.available() >= 7) {
    byte seconds = bcdToDec(Wire.read() & 0x7F);
    byte minutes = bcdToDec(Wire.read());
    byte hours = bcdToDec(Wire.read() & 0x3F);
    byte dayOfWeek = bcdToDec(Wire.read());
    byte day = bcdToDec(Wire.read());
    byte month = bcdToDec(Wire.read());
    byte year = bcdToDec(Wire.read());
    
    String timeStr = "20";
    if (year < 10) timeStr += "0";
    timeStr += String(year) + "-";
    if (month < 10) timeStr += "0";
    timeStr += String(month) + "-";
    if (day < 10) timeStr += "0";
    timeStr += String(day) + "T";
    if (hours < 10) timeStr += "0";
    timeStr += String(hours) + ":";
    if (minutes < 10) timeStr += "0";
    timeStr += String(minutes) + ":";
    if (seconds < 10) timeStr += "0";
    timeStr += String(seconds) + "Z";
    
    return timeStr;
  }
  
  return "";
}

bool readDHT12(float* temperature, float* humidity) {
  byte data[5];
  
  pinMode(DHT_PIN, OUTPUT);
  digitalWrite(DHT_PIN, LOW);
  delay(20);
  digitalWrite(DHT_PIN, HIGH);
  delayMicroseconds(40);
  pinMode(DHT_PIN, INPUT);
  
  unsigned long timeout = micros();
  while (digitalRead(DHT_PIN) == HIGH) {
    if (micros() - timeout > 100) return false;
  }
  
  timeout = micros();
  while (digitalRead(DHT_PIN) == LOW) {
    if (micros() - timeout > 100) return false;
  }
  
  timeout = micros();
  while (digitalRead(DHT_PIN) == HIGH) {
    if (micros() - timeout > 100) return false;
  }
  
  for (int i = 0; i < 5; i++) {
    data[i] = readByte();
  }
  
  byte checksum = data[0] + data[1] + data[2] + data[3];
  if (checksum != data[4]) return false;
  
  *humidity = data[0] + (data[1] * 0.1);
  
  if (data[2] & 0x80) {
    *temperature = -((data[2] & 0x7F) + (data[3] * 0.1));
  } else {
    *temperature = data[2] + (data[3] * 0.1);
  }
  
  if (*humidity > 100 || *humidity < 0 || *temperature > 60 || *temperature < -40) {
    return false;
  }
  
  return true;
}

byte readByte() {
  byte value = 0;
  
  for (int i = 0; i < 8; i++) {
    unsigned long timeout = micros();
    while (digitalRead(DHT_PIN) == LOW) {
      if (micros() - timeout > 100) return 0;
    }
    
    delayMicroseconds(30);
    
    if (digitalRead(DHT_PIN) == HIGH) {
      value |= (1 << (7 - i));
    }
    
    timeout = micros();
    while (digitalRead(DHT_PIN) == HIGH) {
      if (micros() - timeout > 100) return 0;
    }
  }
  
  return value;
}

void showSummary() {
  Serial.println("\n============== SUMMARY ==============");
  
  // Session duration
  unsigned long sessionDuration = (millis() - sessionStartTime) / 60000;  // minutes
  Serial.print("Session Duration: ");
  Serial.print(sessionDuration);
  Serial.println(" minutes");
  
  Serial.print("Total readings: ");
  Serial.println(readingCount);
  
  Serial.print("Light Level - Min: ");
  Serial.print(minLight);
  Serial.print("  Max: ");
  Serial.println(maxLight);
  
  Serial.print("Temperature - Min: ");
  Serial.print(minTemp, 1);
  Serial.print("°C  Max: ");
  Serial.print(maxTemp, 1);
  Serial.println("°C");
  
  Serial.print("Humidity    - Min: ");
  Serial.print(minHumidity, 1);
  Serial.print("%   Max: ");
  Serial.print(maxHumidity, 1);
  Serial.println("%");
  
  Serial.print("UV Index    - Min: ");
  Serial.print(minUV, 1);
  Serial.print("  Max: ");
  Serial.println(maxUV, 1);
  
  Serial.println("\n--- VITAMIN D TRACKING ---");
  Serial.print("Total Vitamin D Produced: ");
  Serial.print(cumulativeVitaminD, 0);
  Serial.println(" IU");
  
  Serial.print("Daily Target: 600-800 IU (RDA) | 1000-4000 IU (Optimal)");
  Serial.println();
  
  if (cumulativeVitaminD < 600) {
    Serial.println("Status: Below daily minimum");
  } else if (cumulativeVitaminD < 1000) {
    Serial.println("Status: Meeting minimum (consider more)");
  } else if (cumulativeVitaminD < 4000) {
    Serial.println("Status: ✓ Optimal range");
  } else {
    Serial.println("Status: ⚠️  High (safe limit: 4000 IU/day)");
  }
  
  Serial.print("\nCumulative SED: ");
  Serial.print(cumulativeSED, 2);
  Serial.println(" (Safe limit: 3-4 SED/day)");
  
  if (cumulativeSED > 3.0) {
    Serial.println("⚠️  WARNING: High sunburn risk!");
  }
  
  Serial.println("=====================================\n");
}

void resetVitaminDSession() {
  cumulativeVitaminD = 0.0;
  cumulativeSED = 0.0;
  sessionStartTime = millis();
  lastReadTime = millis();
  readingCount = 0;
  
  maxTemp = -999;
  minTemp = 999;
  maxHumidity = -999;
  minHumidity = 999;
  maxLight = -1;
  minLight = 9999;
  maxUV = -1;
  minUV = 9999;
  
  Serial.println("\n✓ Vitamin D session reset!\n");
}

void setRTCTime() {
  Serial.println("\nSetting RTC to: 2026/02/04 12:00:00");
  
  Wire.beginTransmission(RTC_ADDRESS);
  Wire.write(0x00);
  Wire.write(decToBcd(0));   // Seconds
  Wire.write(decToBcd(0));   // Minutes
  Wire.write(decToBcd(12));  // Hours
  Wire.write(decToBcd(3));   // Day of week
  Wire.write(decToBcd(4));   // Day
  Wire.write(decToBcd(2));   // Month
  Wire.write(decToBcd(26));  // Year (2026)
  byte error = Wire.endTransmission();
  
  if (error == 0) {
    Serial.println("✓ Time set successfully!\n");
  } else {
    Serial.print("✗ Failed to set time. Error: ");
    Serial.println(error);
  }
}

void initializeRTC() {
  Serial.println("\nInitializing RTC...");
  
  Wire.beginTransmission(RTC_ADDRESS);
  Wire.write(0x0F);
  Wire.write(0x00);
  Wire.endTransmission();
  
  Wire.beginTransmission(RTC_ADDRESS);
  Wire.write(0x00);
  Wire.endTransmission();
  
  Wire.requestFrom(RTC_ADDRESS, 1);
  if (Wire.available()) {
    byte seconds = Wire.read();
    seconds &= 0x7F;
    
    Wire.beginTransmission(RTC_ADDRESS);
    Wire.write(0x00);
    Wire.write(seconds);
    Wire.endTransmission();
  }
  
  Serial.println("✓ RTC initialized!");
  Serial.println("Send 'S' to set the time.\n");
}

byte bcdToDec(byte val) {
  return ((val / 16 * 10) + (val % 16));
}

byte decToBcd(byte val) {
  return ((val / 10 * 16) + (val % 10));
}
