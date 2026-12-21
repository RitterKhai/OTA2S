# OTA2S

Mạch khuếch đại vi sai hai tầng bù Miller trên TSMC CRN65LP 65 nm. Project gồm hai testbench, script tạo schematic và netlist, cùng chương trình Python chạy sizing thủ công, qua API hoặc bằng random search.

| Testbench | Phép đo |
| --- | --- |
| [OTA2S_TB](OTA2S_TB.png) | Điểm làm việc, gain, băng thông, phase margin và nhiễu quy về đầu vào |
| [OTA2S_SR_TB](OTA2S_SR_TB.png) | Slew rate khi OTA mắc hồi tiếp đơn vị |

## Kiểm tra Python

```bash
cd 2_Code
python -m unittest discover -s tests
python HK261_04_De2_RS_main.py --plan --seed 11 --n-new 10
```

## Mô phỏng Cadence

Cần Virtuoso, OCEAN, Spectre, Python 3 và quyền truy cập PDK của TSMC. Cài pandas, matplotlib và openpyxl để chạy flow sizing và xuất bảng tính, đồ thị. Cấu hình `cds.lib` để Virtuoso tìm được thư viện `tsmcN65`. Đặt `OTA2S_MODEL_PATH` tới model Spectre `toplevel.scs` của PDK.

```bash
export OTA2S_CODE="/path/to/OTA2S/2_Code"
export OTA2S_MODEL_PATH="/path/to/PDK/models/spectre/toplevel.scs"
mkdir -p "$HOME/batch_build"

# Chạy từ thư mục Virtuoso có cấu hình cds.lib.
virtuoso -nograph -replay "$OTA2S_CODE/virtuoso_batch/ota2s_build_schematic.il" -log "$HOME/batch_build/build.log" < /dev/null
ocean -nograph -restore "$OTA2S_CODE/virtuoso_batch/ota2s_netlist.ocn" -log "$HOME/batch_build/netlist.log" < /dev/null

cd "$OTA2S_CODE"
python HK261_04_De2_RS_main.py --run --seed 11 --n-new 10 --corner tt
```

Để chạy sizing tương tác, dùng `python HK261_04_De2_Claude_Sizing_main.py`. Chế độ API dùng biến `OTA2S_API_URL` và đọc `LLM_API_KEY` từ môi trường nếu cần.

Topology tham khảo [2-Stage OTA Design](https://github.com/91varunsharma/2-Stage-OTA-Design) và các bài báo của Rashid và Nambath (IEEE TCAS-II, 2022, tr. 199–203), Yang và cộng sự (IEEE TCAS-II, 2024, tr. 2029–2033).