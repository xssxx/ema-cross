# EMA Cross (CDC Action Zone) Backtest

ชุดสคริปต์ backtest กลยุทธ์ **CDC Action Zone** — สัญญาณจากเส้นค่าเฉลี่ยตัดกัน (default EMA 12/26) ใช้ข้อมูลราคาจาก Yahoo Finance ผ่าน `yfinance`

| ไฟล์ | ทำอะไร |
| --- | --- |
| `cdc_backtest.py` | Backtest long / short / long+short เทียบ Buy & Hold ทีละช่วงเวลา (4h หรือ 1d) |
| `cdc_cycle.py` | กรองสัญญาณด้วยเทรนด์ 200 วันและรอบ Bitcoin halving เพื่อปรับขนาด position |
| `cdc_dca.py` | เทียบ DCA รายเดือน กับการเก็บเงินสด ("war chest") แล้วทยอยซื้อเมื่อมีสัญญาณ long |
| `cdc_dashboard.py` | โหลดราคา BTC แล้วสร้าง dashboard HTML แบบ interactive จาก `dashboard_template.html` |
| `CDC.ipynb` | Notebook ทดลองเบื้องต้น |

## ติดตั้ง

ต้องใช้ Python 3.12+ และ [uv](https://docs.astral.sh/uv/)

```bash
uv sync
```

## การใช้งาน

### CDC backtest

```bash
uv run cdc_backtest.py BTCUSD SOLUSD XAUUSD -p 2025 2026 --plot
uv run cdc_backtest.py AAPL -t 1d --ma sma --fast 50 --slow 200 -p 2020-01-01:2024-12-31
```

- ticker: `BTCUSD` แปลงเป็น `BTC-USD` ให้อัตโนมัติ, `XAUUSD` ใช้ gold futures (`GC=F`)
- `-p` ใส่เป็นปี หรือช่วง `start:end` ได้หลายช่วง ถ้าช่วงไม่ทับกันจะคิดผลตอบแทนทบต้นต่อกัน
- `-t 4h` ดึงได้ย้อนหลังแค่ 730 วัน (ข้อจำกัดของ Yahoo)
- `-c` เงินตั้งต้น (default 10,000 USD), ไม่คิดค่าธรรมเนียม

### Trend + Halving cycle

```bash
uv run cdc_cycle.py BTCUSD --start 2020-01-01 --plot
```

ให้คะแนนจากเทรนด์ (ราคาเหนือ/ใต้ SMA 200) + รอบ halving (ภายใน 24 เดือนหลัง halving = ขาขึ้น)

| คะแนน | Long | Short |
| --- | --- | --- |
| ขาขึ้นทั้งคู่ | 100% | 0% |
| ขัดกัน | 50% | 50% |
| ขาลงทั้งคู่ | 0% | 100% |

ปิดการ short เมื่อราคาต่ำกว่า ATH เกิน `--no-short-dd` % (default 70) และคิดค่าธรรมเนียม `--fee` (default 0.1%)
วันที่ halving อยู่ใน `HALVINGS` ใน `cdc_cycle.py`

### DCA vs War chest

```bash
uv run cdc_dca.py BTCUSD -m 10000 -p 2024 2025 2026 --plot
uv run cdc_dca.py --thb   # คิดราคาเป็นบาท
```

เทียบ 6 แบบ: DCA ปกติ, เก็บเงินแล้วซื้อตอนสัญญาณ long (ถือยาว / กรองด้วยเทรนด์ / ขายเมื่อสัญญาณกลับ / ขายเมื่อหลุดเทรนด์ / ขายเมื่อหมดรอบ halving)
แสดง Invested, Final, Profit, XIRR, Max drawdown ต่อช่วงเวลา

### Dashboard

```bash
uv run cdc_dashboard.py
```

สร้าง `cdc_dashboard.html` (ไม่ได้ commit เพราะสร้างใหม่ได้) แล้วเปิดในเบราว์เซอร์ ปรับค่า MA, เงินรายเดือน, ค่าธรรมเนียม, สกุลเงิน USD/THB ได้ในหน้าเว็บ

## หมายเหตุ

ผลลัพธ์เป็นการทดสอบย้อนหลังเพื่อการศึกษา ไม่ใช่คำแนะนำการลงทุน ผลในอดีตไม่รับประกันอนาคต
