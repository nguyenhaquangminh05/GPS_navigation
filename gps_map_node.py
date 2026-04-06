#!/usr/bin/env python3
import asyncio
import json
import math
import threading
import webbrowser

from aiohttp import web
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import NavSatFix


HTML_PAGE = """
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8" />
  <title>ROS2 GPS Front Realtime Map</title>
  <meta name="viewport" content="width=device-width, initial-scale=1.0">

  <link
    rel="stylesheet"
    href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"
    crossorigin=""
  />
  <script
    src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"
    crossorigin=""
  ></script>

  <style>
    html, body {
      margin: 0;
      padding: 0;
      height: 100%;
      font-family: Arial, sans-serif;
    }

    #topbar {
      padding: 10px 14px;
      background: #f5f5f5;
      border-bottom: 1px solid #ddd;
      font-size: 14px;
      line-height: 1.8;
    }

    #map {
      width: 100%;
      height: calc(100% - 86px);
    }

    .status {
      font-weight: bold;
    }

    .mono {
      font-family: monospace;
    }
  </style>
</head>
<body>
  <div id="topbar">
    <div>
      <span class="status" id="ws-status">Connecting...</span>
      <span style="margin-left: 16px;">Fix: <span id="fix-val">--</span></span>
      <span style="margin-left: 16px;">Sats: <span id="sats-val">--</span></span>
      <span style="margin-left: 16px;">HDOP: <span id="hdop-val">--</span></span>
      <span style="margin-left: 16px;">Track: <span id="dist-val">0.00 m</span></span>
    </div>
    <div class="mono">
      Lat: <span id="lat-val">--</span>
      &nbsp;&nbsp; Lon: <span id="lon-val">--</span>
      &nbsp;&nbsp; Alt: <span id="alt-val">--</span>
    </div>
  </div>

  <div id="map"></div>

  <script>
    const defaultLat = 21.028511;
    const defaultLon = 105.852020;

    // Zoom cao hơn để nhìn được mức vài mét
    const map = L.map('map').setView([defaultLat, defaultLon], 21);

    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 22,
      attribution: '&copy; OpenStreetMap contributors'
    }).addTo(map);

    const marker = L.circleMarker([defaultLat, defaultLon], {
      radius: 7,
      weight: 2
    }).addTo(map);

    const pathLine = L.polyline([], {weight: 5}).addTo(map);

    let firstFix = true;
    let trail = [];
    let totalDistance = 0.0;

    const wsStatus = document.getElementById('ws-status');
    const latVal = document.getElementById('lat-val');
    const lonVal = document.getElementById('lon-val');
    const altVal = document.getElementById('alt-val');
    const fixVal = document.getElementById('fix-val');
    const satsVal = document.getElementById('sats-val');
    const hdopVal = document.getElementById('hdop-val');
    const distVal = document.getElementById('dist-val');

    function haversineMeters(lat1, lon1, lat2, lon2) {
      const R = 6371000.0;
      const toRad = (deg) => deg * Math.PI / 180.0;
      const dLat = toRad(lat2 - lat1);
      const dLon = toRad(lon2 - lon1);
      const a =
        Math.sin(dLat / 2) ** 2 +
        Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) *
        Math.sin(dLon / 2) ** 2;
      const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
      return R * c;
    }

    function updateMapView() {
      if (trail.length === 0) return;

      if (trail.length === 1) {
        map.setView(trail[0], 21, {animate: true});
        return;
      }

      const bounds = L.latLngBounds(trail);
      map.fitBounds(bounds, {
        padding: [80, 80],
        maxZoom: 22,
        animate: true
      });
    }

    function connectWS() {
      const ws = new WebSocket(`ws://${location.host}/ws`);

      ws.onopen = () => {
        wsStatus.textContent = 'WebSocket connected';
      };

      ws.onclose = () => {
        wsStatus.textContent = 'WebSocket disconnected - retrying...';
        setTimeout(connectWS, 1000);
      };

      ws.onerror = () => {
        wsStatus.textContent = 'WebSocket error';
      };

      ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);

          if (data.lat === null || data.lon === null) {
            return;
          }

          const lat = data.lat;
          const lon = data.lon;
          const alt = data.alt;
          const fixText = data.fix_text ?? '--';
          const sats = data.sats ?? '--';
          const hdop = data.hdop ?? '--';

          latVal.textContent = lat.toFixed(7);
          lonVal.textContent = lon.toFixed(7);
          altVal.textContent = Number.isFinite(alt) ? alt.toFixed(2) + ' m' : 'NaN';
          fixVal.textContent = fixText;
          satsVal.textContent = sats;
          hdopVal.textContent = Number.isFinite(hdop) ? hdop.toFixed(2) : hdop;

          marker.setLatLng([lat, lon]);
          marker.bindPopup(
            `lat=${lat.toFixed(7)}<br>` +
            `lon=${lon.toFixed(7)}<br>` +
            `alt=${Number.isFinite(alt) ? alt.toFixed(2) : 'NaN'} m<br>` +
            `fix=${fixText}<br>` +
            `sats=${sats}<br>` +
            `hdop=${Number.isFinite(hdop) ? hdop.toFixed(2) : hdop}`
          );

          if (firstFix) {
            trail.push([lat, lon]);
            pathLine.setLatLngs(trail);
            updateMapView();
            firstFix = false;
            return;
          }

          const last = trail[trail.length - 1];
          const d = haversineMeters(last[0], last[1], lat, lon);

          // chỉ thêm điểm mới nếu dịch chuyển đủ lớn
          // để tránh jitter khi chỉ đi vài mét
          if (d >= 0.3) {
            trail.push([lat, lon]);
            pathLine.setLatLngs(trail);
            totalDistance += d;
            distVal.textContent = totalDistance.toFixed(2) + ' m';
            updateMapView();
          } else {
            // vẫn cập nhật marker hiện tại
            marker.setLatLng([lat, lon]);
          }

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
        self.declare_parameter('open_browser', True)

        self.topic_name = self.get_parameter('topic_name').value
        self.host = self.get_parameter('host').value
        self.port = self.get_parameter('port').value
        self.open_browser = self.get_parameter('open_browser').value

        self.latest_data = {
            'lat': None,
            'lon': None,
            'alt': None,
            'fix_status': None,
            'fix_text': None,
            'sats': None,
            'hdop': None,
        }
        self.data_lock = threading.Lock()

        self.ws_clients = set()
        self.ws_loop = None
        self.server_thread = None

        self.subscription = self.create_subscription(
            NavSatFix,
            self.topic_name,
            self.gps_callback,
            10
        )

        self.get_logger().info(f'Subscribing to topic: {self.topic_name}')
        self.start_web_server()

    def fix_status_to_text(self, status_code: int) -> str:
        if status_code == NavSatStatus.STATUS_NO_FIX:
            return "NO FIX"
        if status_code == NavSatStatus.STATUS_FIX:
            return "GPS"
        if status_code == NavSatStatus.STATUS_SBAS_FIX:
            return "SBAS"
        if status_code == NavSatStatus.STATUS_GBAS_FIX:
            return "RTK/SBAS"
        return f"UNKNOWN({status_code})"

    def gps_callback(self, msg: NavSatFix):
        lat = msg.latitude
        lon = msg.longitude
        alt = msg.altitude

        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            self.get_logger().warn(f'Invalid GPS coordinate: lat={lat}, lon={lon}')
            return

        hdop_est = None
        if len(msg.position_covariance) >= 1 and msg.position_covariance[0] >= 0.0:
            hdop_est = math.sqrt(msg.position_covariance[0])

        with self.data_lock:
            self.latest_data = {
                'lat': float(lat),
                'lon': float(lon),
                'alt': float(alt),
                'fix_status': int(msg.status.status),
                'fix_text': self.fix_status_to_text(int(msg.status.status)),
                'sats': None,
                'hdop': float(hdop_est) if hdop_est is not None else None,
            }

        self.get_logger().info(
            f'GPS update -> lat={lat:.7f}, lon={lon:.7f}, alt={alt:.2f}, '
            f'fix={self.latest_data["fix_text"]}'
        )

        if self.ws_loop is not None:
            asyncio.run_coroutine_threadsafe(
                self.broadcast_position(),
                self.ws_loop
            )

    async def handle_index(self, request):
        return web.Response(text=HTML_PAGE, content_type='text/html')

    async def websocket_handler(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)

        self.ws_clients.add(ws)

        with self.data_lock:
            payload = dict(self.latest_data)
        await ws.send_str(json.dumps(payload))

        try:
            async for _ in ws:
                pass
        finally:
            self.ws_clients.discard(ws)

        return ws

    async def broadcast_position(self):
        if not self.ws_clients:
            return

        with self.data_lock:
            payload = json.dumps(self.latest_data)

        dead_clients = []
        for ws in list(self.ws_clients):
            try:
                await ws.send_str(payload)
            except Exception:
                dead_clients.append(ws)

        for ws in dead_clients:
            self.ws_clients.discard(ws)

    async def _start_aiohttp_app(self):
        app = web.Application()
        app.add_routes([
            web.get('/', self.handle_index),
            web.get('/ws', self.websocket_handler),
        ])

        runner = web.AppRunner(app)
        await runner.setup()

        site = web.TCPSite(runner, self.host, self.port)
        await site.start()

        self.get_logger().info(f'Web server running at http://{self.host}:{self.port}')

        if self.open_browser:
            webbrowser.open(f'http://{self.host}:{self.port}')

        while True:
            await asyncio.sleep(3600)

    def _run_server_thread(self):
        self.ws_loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.ws_loop)
        self.ws_loop.run_until_complete(self._start_aiohttp_app())

    def start_web_server(self):
        self.server_thread = threading.Thread(target=self._run_server_thread, daemon=True)
        self.server_thread.start()


def main(args=None):
    rclpy.init(args=args)
    node = GpsMapNode()

    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            node.destroy_node()
        except Exception:
            pass
        try:
            if rclpy.ok():
                rclpy.shutdown()
        except Exception:
            pass


if __name__ == '__main__':
    main()
