# GPS_RTK_nuc

A comprehensive ROS 2 node project for precise GPS RTK synchronization, path tracking, and autonomous navigation. 

This system manages dual GNSS rovers (front and rear), processes RTCM correction data via RF, synchronizes position data via UTC time, and offers both local and web-based control panels to track, match, and navigate along recorded paths.

🎥 **Demo Video:** [View on Google Drive](https://drive.google.com/drive/folders/1p5c4pLcCiUqBaGhKfWAgKth58EqtimX7?hl=vi)

---

## 📂 Project Structure

```text
GPS_RTK_nuc/
├── data/               # Contains recorded path data (CSV files)
│   ├── gps_base_path.csv
│   └── gps_front_path.csv
├── firmware/           # Microcontroller firmware for the ESP32 (formerly code_esp32)
├── scripts/            # Utility scripts (e.g., path drawing, startup scripts)
│   ├── draw_path.py
│   └── run_gps_web_panel.sh
├── src/                # Core ROS 2 Python nodes and modules
│   ├── gps_control_panel.py   # Local GUI (Tkinter) control panel
│   ├── gps_map_node.py        # Node to serve real-time map visualizations
│   ├── gps_web_panel.py       # Web-based control panel (Flask)
│   ├── main.py                # Main Dual GPS Heading ROS 2 Node
│   ├── path_logger.py         # Node to record path to CSV
│   ├── route_matcher.py       # Node to follow recorded paths (Teach & Repeat)
│   └── serial_bridge_node.py  # Bridge node for ESP32 (Odometry & cmd_vel)
└── test/               # Hardware testing scripts (UART, RTCM, RF)
```

---

## 🏗️ Architecture & Algorithm Overview

The overall software architecture is designed following a modular ROS 2 framework. The `main.py` node acts as the central communication hub, collecting RTCM correction messages from the RF receiver and synchronized GNSS measurements from the dual RTK receivers. These synchronized positioning data are published as ROS topics and consumed by dedicated modules for trajectory recording, map visualization, and autonomous route tracking.

The recorded trajectories are stored in CSV format and can later be reused by the `route_matcher.py` node to implement a Teach & Repeat navigation strategy. Both the desktop GUI and the web-based control panel provide a unified interface for launching, monitoring, and controlling the entire navigation pipeline, making the system suitable for real-time autonomous ground vehicle applications.

![Algorithm Flowchart](/home/minh/Downloads/algorithm.png)

---

## 🛠️ Hardware Requirements

- **Computing Unit**: 
  - Intel NUC, Mini PC, or Jetson running Ubuntu 22.04 and ROS 2 Humble.
- **Microcontroller**: 
  - ESP32 Development Board (used for serial bridging or specific hardware control, see `firmware/`).
- **GNSS/RTK Modules**: 
  - **Front Rover**: 1x RTK GNSS Receiver (e.g., Ublox ZED-F9P) connected via USB (`/dev/ttyACM1`).
  - **Rear Rover**: 1x RTK GNSS Receiver (e.g., Ublox ZED-F9P) connected via USB (`/dev/ttyUSB0`).
  - *Note: Two rovers are used to calculate an accurate heading/yaw without needing a magnetometer.*
- **Antennas**:
  - 2x GNSS Antennas (mounted at the front and rear of the vehicle).
  - 1x RF Antenna (to receive RTCM correction data).
- **RF Communication**:
  - 1x RF Receiver Module / Telemetry Radio connected via USB (`/dev/ttyUSB2`) to receive RTCM 3.x correction data from a Local Base Station or NTRIP Caster.
- **Cables & Power**:
  - High-quality USB cables for stable serial communication.
  - Power supply/battery capable of powering the NUC, ESP32, and all receivers.

---

## ⚙️ Environment Setup

1. **OS**: Ubuntu 22.04 LTS
2. **ROS Distro**: ROS 2 Humble
3. **Python Version**: Python 3.10+

Install necessary Python libraries:
```bash
pip install pyserial pynmea2 matplotlib numpy pandas flask folium
```
*Note: Ensure `rclpy` and `sensor_msgs` are installed via your ROS 2 distro.*

---

## 🚀 Usage

### 1. Main GPS Node
Run the main node to start receiving RTCM data and publishing GPS fixes for both rovers:
```bash
cd src
python3 main.py
```
This node publishes the synchronized topics: `/gps/front/fix` and `/gps/rear/fix`.

### 2. Control Panels
You can manage the system using either a local GUI or a web interface.

**Local GUI (Tkinter):**
```bash
cd src
python3 gps_control_panel.py
```

**Web Panel:**
```bash
cd scripts
./run_gps_web_panel.sh
```
*The web panel runs on `http://127.0.0.1:8000` by default.*

### 3. Visualizing Path Data
To visualize recorded paths from CSV files:
```bash
cd scripts
python3 draw_path.py --input ../data/gps_front_path.csv --show
```

---

## 🧠 Navigation (Teach & Repeat)
The path matching functionality has been significantly upgraded. To autonomously follow a logged path, use the control panel to activate the **Match** mode, which internally executes `route_matcher.py`. 

This node utilizes advanced Lookahead algorithms, Cross-Track Error calculations, and a `GO_TO_JOIN` state machine for robust navigation.

---

## 🏃‍♂️ Step-by-Step Workflow

Below are the standard steps to operate the autonomous vehicle system, from acquiring GPS data to making the vehicle automatically follow a trajectory:

**Step 1: Start the Core GPS System**
Open a terminal and run the main node to communicate with the 2 GPS modules and receive RTCM corrections:
```bash
cd ~/GPS_RTK_nuc/src
python3 main.py
```
*(Ensure the node reports receiving a Fix coordinate for both Front and Base/Rear).*

**Step 2: Open the Control Panel**
Open a new terminal and run the Web Panel (or the GUI Control Panel):
```bash
cd ~/GPS_RTK_nuc/scripts
./run_gps_web_panel.sh
```
Access `http://127.0.0.1:8000` in your web browser to control the system.

**Step 3: Record a Route (Teach Mode)**
- Drive the vehicle manually to the starting position.
- Click **"Turn on Path Logger"** (Bật lưu path) on the Web Panel.
- Drive the vehicle along the route you want the system to learn.
- When finished, click **"Turn off Path Logger"** (Tắt lưu path). The route will be saved as a CSV file in the `~/log/` directory.

**Step 4: Autonomous Route Following (Repeat Mode)**
- Drive the vehicle close to the starting point of the recently saved route.
- Ensure the Path Logger is turned off.
- Click **"Turn on Match"** (Bật match đường) on the Web Panel. 
- The vehicle will automatically navigate to join the path (GO_TO_JOIN) and strictly follow the route (FOLLOW_ROUTE) to reach the destination.

**Step 5: Review the Trajectory (Optional)**
If you want to view a plotted graph of the trajectory traveled:
```bash
cd ~/GPS_RTK_nuc/scripts
python3 draw_path.py --input ~/log/teach_path_XXXX.csv --show
```

---

## 💻 ESP32 Firmware Instructions

The `firmware/` folder contains the PlatformIO project for the ESP32.
1. Install [PlatformIO](https://platformio.org/).
2. Open the `firmware/` directory in VSCode.
3. Build and upload to your ESP32 device.
