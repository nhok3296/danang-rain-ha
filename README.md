# Đà Nẵng Rain — Home Assistant Custom Integration

Custom Integration độc lập cho Home Assistant OS, lấy dữ liệu mưa, điểm ngập và mực nước sông trực tiếp từ hệ thống chính thức của TP. Đà Nẵng: **[muangap.danang.gov.vn](https://muangap.danang.gov.vn/)**.

## Tính năng chính

- **Tự động xác định trạm gần nhà** dựa trên tọa độ `zone.home` của Home Assistant bằng công thức Haversine (không hardcode tọa độ).
- **Phân biệt rõ các khoảng thời gian mưa**:
  - Lượng mưa 10 phút gần nhất (`depth` từ `/v1/stations`)
  - Lượng mưa 1 giờ gần nhất (`detail_hourly_report`)
  - Lượng mưa tích lũy trong ngày (`detail_hourly_report` từ `00:00` theo giờ Việt Nam UTC+7)
  - Lượng mưa 24 giờ (`total_depth_24_hours`)
- **Theo dõi ngập lụt đa nguồn**:
  - Các tháp báo ngập / báo lũ tự động (`flood_1m5`, `flood_3m` từ `/v2/client/water_station/list_all`, quy đổi chuẩn sang `cm`).
  - Các điểm báo ngập đang hoạt động (`floodStatus == 1` và chưa kết thúc từ `/v1/flood/reports`).
- **Theo dõi mực nước sông** (`water_level` từ `/v2/client/water_station/list_all`, đơn vị `m`).
- **Không bịa dữ liệu**: Nếu không có trạm nào trong bán kính cấu hình (mặc định `5 km`), sensor sẽ báo không có dữ liệu gần nhà thay vì lấy trạm ở xa.
- **Giao diện cấu hình 100% tiếng Việt** (Config Flow + Options Flow + Diagnostics).

---

## Cài đặt

### Cách 1: Cài đặt qua HACS (Custom Repository)

1. Mở **HACS** trong Home Assistant → **Integrations** → dấu 3 chấm góc trên phải → **Custom repositories**.
2. Nhập URL repository GitHub của bạn, chọn Category: **Integration** → **Add**.
3. Tìm **Đà Nẵng Rain** → **Download** → Khởi động lại Home Assistant.

### Cách 2: Cài đặt thủ công (hoặc bằng file ZIP)

1. Giải nén file `danang_rain_v1.0.0.zip` hoặc sao chép thư mục `custom_components/danang_rain/` vào `/config/custom_components/danang_rain/` trên Home Assistant OS.
2. Khởi động lại Home Assistant.
3. Vào **Cài đặt (Settings)** → **Thiết bị & Dịch vụ (Devices & Services)** → **Thêm tích hợp (Add Integration)** → tìm **Đà Nẵng Rain**.

---

## Cấu hình

Trong Config Flow / Options Flow, bạn có thể tùy chỉnh:

| Tham số | Mặc định | Ý nghĩa |
|---|---|---|
| Tên hệ thống | `Đà Nẵng Rain` | Tên thiết bị hiển thị trong HA |
| Bán kính tìm trạm | `5 km` | Chỉ lấy các trạm mưa/ngập/sông trong bán kính này quanh `zone.home` |
| Số lượng trạm mưa | `3` | Số trạm mưa gần nhất dùng để tính giá trị lớn nhất quanh nhà |
| Chu kỳ cập nhật | `5 phút` | Tần suất gọi API `muangap-api.danang.gov.vn` |
| Ngưỡng mưa lớn | `16 mm/h` | Ngưỡng kích hoạt `binary_sensor.danang_heavy_rain` |
| Ngưỡng cảnh báo ngập | `10 cm` | Ngưỡng kích hoạt `binary_sensor.danang_flood_warning` |
| Ngưỡng mực nước sông | `2.5 m` | Ngưỡng kích hoạt `binary_sensor.danang_river_level_warning` |
| Chế độ theo dõi | `all` | `all` (Mưa + Ngập + Sông), `rain_and_flood`, hoặc `rain_only` |

---

## Danh sách Entity

### Nhóm Lượng mưa
- `sensor.danang_rain_nearest` (`mm`): Lượng mưa chu kỳ 10 phút tại trạm gần nhất.
- `sensor.danang_rain_intensity`: Mức độ mưa theo phân loại của web (`Không mưa`, `Mưa nhỏ`, `Mưa vừa`, `Mưa to`, `Mưa rất to`).
- `sensor.danang_rain_nearest_name`: Tên trạm mưa gần nhất.
- `sensor.danang_rain_nearest_distance` (`km`): Khoảng cách đến trạm mưa gần nhất.
- `sensor.danang_rain_nearby_max` (`mm`): Lượng mưa 10 phút lớn nhất trong các trạm quanh nhà (kèm `max_1h_mm`, `max_today_mm`, `max_24h_mm` trong attributes).
- `sensor.danang_rain_nearby_station_count`: Số trạm mưa hợp lệ trong bán kính.
- `sensor.danang_rain_1h` (`mm`): Lượng mưa 1 giờ gần nhất.
- `sensor.danang_rain_today` (`mm`): Lượng mưa tích lũy từ `00:00` hôm nay.
- `sensor.danang_rain_24h` (`mm`): Lượng mưa tích lũy 24 giờ.

### Nhóm Ngập lụt
- `sensor.danang_flood_nearest` (`cm`): Mức ngập tại điểm đo gần nhất.
- `sensor.danang_flood_nearest_name`: Tên điểm đo/báo ngập gần nhất.
- `sensor.danang_flood_nearest_distance` (`km`): Khoảng cách đến điểm ngập gần nhất.
- `sensor.danang_flood_nearby_max` (`cm`): Mức ngập lớn nhất trong bán kính.
- `sensor.danang_flood_nearby_count`: Số điểm đang có ngập (`> 0 cm`) trong bán kính.

### Nhóm Mực nước sông
- `sensor.danang_river_level_nearest` (`m`): Mực nước sông tại trạm gần nhất trong bán kính.
- `sensor.danang_river_level_nearest_name`: Tên trạm mực nước sông gần nhất.

### Nhóm Hệ thống & Cảnh báo
- `sensor.danang_data_last_update`: Thời điểm cập nhật thành công gần nhất.
- `sensor.danang_data_status`: Trạng thái dữ liệu (`ok`, `no_nearby_stations`, `partial_cached`, `partial_error`, `cached`, `error`).
- `binary_sensor.danang_heavy_rain`: Bật khi mưa vượt ngưỡng mưa lớn.
- `binary_sensor.danang_flood_warning`: Bật khi có điểm ngập vượt ngưỡng cảnh báo.
- `binary_sensor.danang_river_level_warning`: Bật khi mực nước sông vượt ngưỡng.
- `binary_sensor.danang_rain_data_available`: Trạng thái khả dụng của dữ liệu gần nhà.

---

## Automation mẫu

Xem file [examples/automations_danang_rain.yaml](examples/automations_danang_rain.yaml) để dùng trực tiếp với `notify.thongbao` và `tts.google_vi_com_vn` (đã tích hợp `for:` xác nhận ổn định và `cooldown` 30 phút chống spam).

---

## Xử lý lỗi API & Giữ dữ liệu khi web sập

- Integration sử dụng `aiohttp` bất đồng bộ với timeout `15s` và tự động thử lại tối đa 2 lần nếu gặp lỗi mạng/5xx, không bao giờ làm treo Home Assistant.
- **Giữ nguyên thông số cũ khi web sập**:
  - Khi toàn bộ API `muangap-api.danang.gov.vn` bị sập/timeout, mọi sensor và cảnh báo giữ nguyên giá trị gần nhất thay vì chuyển sang `unavailable` (tránh báo giả automation khi web hồi phục).
  - `sensor.danang_data_status` chuyển sang `cached` (kèm `using_cached_data`, `consecutive_failures`, `cache_age_minutes`, `last_error`), `sensor.danang_data_last_update` giữ nguyên thời điểm cập nhật live cuối cùng, và `binary_sensor.danang_rain_data_available` chuyển sang `off` để cảnh báo mất kết nối.
  - Khi chỉ một phần endpoint lỗi (hoặc trả danh sách trạm rỗng bất thường), chỉ phần lỗi được giữ từ cache (`data_status = partial_cached`), các endpoint khỏe vẫn cập nhật mới bình thường.
- **Lưu cache bền vững qua khởi động lại HA**: Dữ liệu gần nhất được lưu vào `.storage/danang_rain.<entry_id>`, nên kể cả khi khởi động lại Home Assistant đúng lúc web đang sập thì thông số cũ vẫn được khôi phục đầy đủ.
- Có hỗ trợ **Diagnostics** (tải file JSON chẩn đoán ngay trong giao diện thiết bị của HA, tự động ẩn tọa độ nhà).
