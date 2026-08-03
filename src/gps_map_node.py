#!/usr/bin/env python3
import asyncio
import json
import threading
import webbrowser

from aiohttp import web
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import NavSatFix, NavSatStatus


HTML_PAGE = """
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8" />
  <title>ROS2 GPS Realtime Map</title>
  <meta name="viewport" content="width=device-width, initial-scale=1.0">

  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" crossorigin=""/>
  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" crossorigin=""></script>

  <style>
    html, body { margin: 0; padding: 0; height: 100%; font-family: Arial, sans-serif; }
    #topbar { padding: 10px 14px; background: #f5f5f5; border-bottom: 1px solid #ddd; font-size: 14px; line-height: 1.8; }
    #map { width: 100%; height: calc(100% - 86px); }
    .status { font-weight: bold; }
    .mono { font-family: monospace; }
    
    /* Style for Lock/Unlock button */
    #lock-btn {
        padding: 6px 12px;
        font-weight: bold;
        color: white;
        background-color: #dc3545; /* Default red */
        border: none;
        border-radius: 4px;
        cursor: pointer;
        margin-left: 20px;
        transition: background-color 0.2s;
    }
    #lock-btn.unlocked {
        background-color: #28a745; /* Green */
    }
  </style>
</head>
<body>
  <div id="topbar">
    <div>
      <span class="status" id="ws-status">Connecting...</span>
      <span style="margin-left: 16px;">Fix: <span id="fix-val" style="color: blue; font-weight: bold;">--</span></span>
      <span style="margin-left: 16px;">Track: <span id="dist-val">0.00 m</span></span>
      
      <button id="lock-btn">⛔ LOCKED (Click to Unlock Path Drawing)</button>

    </div>
    <div class="mono">
      Lat: <span id="lat-val">--</span>
      &nbsp;&nbsp; Lon: <span id="lon-val">--</span>
    </div>
  </div>

  <div id="map"></div>

  <script>
    const defaultLat = 21.028511;
    const defaultLon = 105.852020;

    const map = L.map('map').setView([defaultLat, defaultLon], 22);

    L.tileLayer('http://mt0.google.com/vt/lyrs=s&hl=en&x={x}&y={y}&z={z}', {
      maxZoom: 24, maxNativeZoom: 21, attribution: '&copy; Google'
    }).addTo(map);

    const marker = L.circleMarker([defaultLat, defaultLon], {
      radius: 4, weight: 2, color: 'red', fillColor: '#f03', fillOpacity: 1
    }).addTo(map);

    const pathLine = L.polyline([], {color: '#00FF00', weight: 4}).addTo(map);

    let firstFix = true;
    let trail = [];
    let totalDistance = 0.0;
    
    // --- POSITION LOCK LOGIC ---
    let isLocked = true; // Default locked to prevent drifting
    const lockBtn = document.getElementById('lock-btn');
    
    lockBtn.addEventListener('click', () => {
        isLocked = !isLocked;
        if (isLocked) {
            lockBtn.textContent = "⛔ LOCKED (Click to Unlock Path Drawing)";
            lockBtn.classList.remove('unlocked');
        } else {
            lockBtn.textContent = "✅ UNLOCKED (Click to Lock Position)";
            lockBtn.classList.add('unlocked');
        }
    });

    const wsStatus = document.getElementById('ws-status');
    const latVal = document.getElementById('lat-val');
    const lonVal = document.getElementById('lon-val');
    const fixVal = document.getElementById('fix-val');
    const distVal = document.getElementById('dist-val');

    function haversineMeters(lat1, lon1, lat2, lon2) {
      const R = 6371000.0;
      const toRad = (deg) => deg * Math.PI / 180.0;
      const dLat = toRad(lat2 - lat1);
      const dLon = toRad(lon2 - lon1);
      const a = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
      return R * (2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a)));
    }

    function updateMapView() {
      if (trail.length === 0) return;
      if (trail.length === 1) { map.setView(trail[0], 22, {animate: true}); return; }
      map.fitBounds(L.latLngBounds(trail), { padding: [20, 20], maxZoom: 23, animate: true });
    }

    function connectWS() {
      const ws = new WebSocket(`ws://${location.host}/ws`);

      ws.onopen = () => { wsStatus.textContent = 'WS Connected'; };
      ws.onclose = () => { wsStatus.textContent = 'WS Disconnected...'; setTimeout(connectWS, 1000); };
      ws.onerror = () => { wsStatus.textContent = 'WS Error'; };

      ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (data.lat === null || data.lon === null) return;

          const lat = data.lat;
          const lon = data.lon;
          
          // Update topbar text (numbers change to indicate active GPS)
          latVal.textContent = lat.toFixed(7);
          lonVal.textContent = lon.toFixed(7);
          fixVal.textContent = data.fix_text;

          // IF LOCKED -> SKIP DRAWING MARKER AND PATH
          if (isLocked && !firstFix) return;

          if (firstFix) {
            marker.setLatLng([lat, lon]);
            trail.push([lat, lon]);
            pathLine.setLatLngs(trail);
            updateMapView();
            firstFix = false;
            return;
          }

          const last = trail[trail.length - 1];
          const d = haversineMeters(last[0], last[1], lat, lon);

          // Only draw when movement >= 0.3m to smooth the path
          if (d >= 0.3) {
            trail.push([lat, lon]);
            pathLine.setLatLngs(trail);
            totalDistance += d;
            distVal.textContent = totalDistance.toFixed(2) + ' m';
            updateMapView();
          } 
          marker.setLatLng([lat, lon]);

        } catch (err) {
          console.error('Bad WS message:', err);
        }
      };
    }
    connectWS();
  </script>
</body>
</html>
"""


class GpsMapNode(Node):
    def __init__(self):
        super().__init__('gps_map_node')

        self.declare_parameter('topic_name', '/gps/front/fix')
        self.declare_parameter('host', '127.0.0.1')
        self.declare_parameter('port', 8000)

        self.topic_name = self.get_parameter('topic_name').value
        self.host = self.get_parameter('host').value
        self.port = self.get_parameter('port').value

        # Ultra-light filter (3 samples) to prevent jagged lines when moving
        self.lat_history = []
        self.lon_history = []
        self.filter_size = 3 

        self.latest_data = {'lat': None, 'lon': None, 'fix_text': None}
        self.data_lock = threading.Lock()

        self.ws_clients = set()
        self.ws_loop = None

        self.subscription = self.create_subscription(NavSatFix, self.topic_name, self.gps_callback, 10)
        self.start_web_server()

    def gps_callback(self, msg: NavSatFix):
        raw_lat = msg.latitude
        raw_lon = msg.longitude

        if not (-90.0 <= raw_lat <= 90.0 and -180.0 <= raw_lon <= 180.0):
            return

        self.lat_history.append(raw_lat)
        self.lon_history.append(raw_lon)
        if len(self.lat_history) > self.filter_size:
            self.lat_history.pop(0)
            self.lon_history.pop(0)

        smooth_lat = sum(self.lat_history) / len(self.lat_history)
        smooth_lon = sum(self.lon_history) / len(self.lon_history)

        with self.data_lock:
            self.latest_data = {
                'lat': float(smooth_lat),
                'lon': float(smooth_lon),
                'fix_text': "RTK FIX",
            }

        if self.ws_loop is not None:
            asyncio.run_coroutine_threadsafe(self.broadcast_position(), self.ws_loop)

    async def handle_index(self, request):
        return web.Response(text=HTML_PAGE, content_type='text/html')

    async def websocket_handler(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.ws_clients.add(ws)
        try:
            async for _ in ws: pass
        finally:
            self.ws_clients.discard(ws)
        return ws

    async def broadcast_position(self):
        if not self.ws_clients: return
        with self.data_lock: payload = json.dumps(self.latest_data)
        dead_clients = []
        for ws in list(self.ws_clients):
            try: await ws.send_str(payload)
            except: dead_clients.append(ws)
        for ws in dead_clients: self.ws_clients.discard(ws)

    async def _start_aiohttp_app(self):
        app = web.Application()
        app.add_routes([web.get('/', self.handle_index), web.get('/ws', self.websocket_handler)])
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, self.host, self.port)
        await site.start()
        print(f"Web server running at http://{self.host}:{self.port}")
        while True: await asyncio.sleep(3600)

    def _run_server_thread(self):
        self.ws_loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.ws_loop)
        self.ws_loop.run_until_complete(self._start_aiohttp_app())

    def start_web_server(self):
        threading.Thread(target=self._run_server_thread, daemon=True).start()

def main(args=None):
    rclpy.init(args=args)
    node = GpsMapNode()
    try: rclpy.spin(node)
    except KeyboardInterrupt: pass
    finally: rclpy.shutdown()

if __name__ == '__main__':
    main()
