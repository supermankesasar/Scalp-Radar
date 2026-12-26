# Gemini R8 design transcript (historical blueprint)

**The final `R8_FROZEN.md` addendum takes precedence over every contradictory detail below.** In particular, do not use the obsolete SUB_FEE_EDGE label, 2-bit coverage, or omit 15m. Retained as design provenance, not a statement of verified exchange behavior or implemented features.

### Catatan Koreksi yang Diterima (Implikasi Penting)

Lima temuan kode dari ChatGPT menggeser interpretasi kita secara material — terutama pada **`PURE_INV SHORT 60m`**:

* Gross market excess **`+0,1825%`** dan gross matched excess **`+0,1462%`**, sedangkan net market excess **`-0,0175%`** (karena biaya taker `0,20%` hanya dipotong dari strategi).
* Artinya, sinyal itu **bukan tanpa daya prediksi (*NO_EDGE*)**, melainkan **`SUB_FEE_EDGE`** (~14,6 bps gross, masih kalah ~5,4 bps dari ongkos *taker round-trip* 20 bps). Itu alasan kuat mengapa R8 **wajib** memisahkan *information edge* (gross) dari *tradability* (net + latensi + spread/slippage) — sekaligus mencatat bahwa R7 sudah bebas dari salah kaprah `#20` dan sudah memiliki *cooldown* per `(symbol, direction, family)`.

---

## 0. Kritik Kritis terhadap Rancangan R8 Sebelum Ditulis ke Kode

Enam risiko arsitektural yang **harus** dikunci sejak awal agar R8 tidak menjadi beban komputasi atau jebakan riset baru:

1. **Asumsi *Lifecycle Linear* Keliru:** Pasar kripto futures jarang berjalan rapi `PRE_MOVE → IGNITION → EXPANSION → CONTINUATION → EXHAUSTION`. Sering terjadi lompatan langsung (`PRE_MOVE → EXHAUSTION/WICK_AND_FADE`), atau `IGNITION → FAILED_BREAK` tanpa pernah `EXPANSION`. R8 **harus** berupa *state machine* bercabang dengan terminal gagal (`FAILED_BREAK`), bukan rantai linear satu arah.
2. **Jangan Campur *Fixed `-3%`* dan *ATR Barrier* ke Satu Ranking:** Pada altcoin hiper-volatil (`ATR_15m = 2,5%`), `-3%` hanya `1,2× ATR` (sering kena *noise*); pada `BTC/ETH` (`ATR_15m = 0,25%`), `-3%` adalah `12× ATR` (nyaris mustahil kena dalam 60m). Gunakan `-3%` **khusus** untuk kontinuitas audit lama, dan jadikan `ATR barrier` sebagai penentu kelayakan primer.
3. **Risiko *SQLite Bloat* dari Kontrol Menit Eksak:** Jika setiap kali 1 koin memicu R7 pada menit `t` Anda menulis 500 baris snapshot pasar ke SQLite, sesi ramai akan membengkakkan DB puluhan MB/jam dan memicu *write contention*. Solusinya: **rekonstruksi *same-minute control* secara *post-session* dari array `1m` kline**, sedangkan saat live cukup tulis **`r8_coverage_compact`** (status bitmask per menit, `<150 KB/hari`).
4. **Hati-Hati dengan Ilusi *Maker Fee* pada `SUB_FEE_EDGE`:** Sinyal seperti `PURE_INV SHORT 60m` (`+14,6 bps` gross) tampak profit `+6–10 bps` jika biaya diturunkan ke *maker* `4–8 bps`. Namun *limit order* gagal terisi ketika harga langsung lari (*adverse selection*). Baseline *tradability* R8 **wajib tetap `0,20%` taker**; simulasi *maker* hanya boleh menjadi uji tambahan dengan syarat harga menyentuh ulang level limit secara konservatif.
5. **Bahaya *Multiple Testing* Baru:** 5 fase × 7 keluarga × 2 arah × 6 target × 2 barrier × 4 exit menghasilkan ratusan kombinasi. Kunci **1 endpoint utama per fase** (*pre-registered*) sebelum sesi R8 berjalan.
6. **Pisahkan *Hot Writer* vs *Batch Evaluator*:** Jangan menjalankan simulasi *target ladder*, 4 *exit engine*, dan *matched control* di dalam *receive loop* `stream_engine.py`. Saat live, R8 hanya menulis *trigger*, *state transition*, *quote probe* ringan, dan *coverage bitmask*; seluruh evaluasi dikerjakan *offline/batch*.



---

## A. R8 Lifecycle Engine (Event-Driven + Raw Trigger Preservation)

### 1. Prinsip Isolasi

Pertahankan tabel/trigger R7 sebagai **kebenaran mentah** (`r8_raw_triggers` = salinan *append-only* dari 7 keluarga R7 tanpa diubah). Lapisan `r8_episodes` dan `r8_lifecycle_transitions` membaca trigger tersebut secara paralel sehingga evaluasi formula independen **tidak pernah hilang**.

### 2. Identitas Episode & Atribusian *First Trigger*

* **Kunci episode:** `episode_id = f"{session_id}:{symbol}:{dir_sign}:{anchor_ts_ms}"` (`dir_sign ∈ {+1, -1}`).
* **Pembukaan episode:** Dibuka saat simbol belum punya episode aktif searah (`IDLE`), lalu muncul kondisi `PRE_MOVE` **atau** salah satu trigger mentah R7.
* **Penutupan episode (`→ IDLE`):** Terjadi jika salah satu terpenuhi:
1. `now - last_event_ts > 60m` (track scalp) atau `> 240m` (track runner), **atau**
2. Harga mematahkan struktur awal: $s(C_{1\text{m}, t} - P_{\text{anchor}}) < -0{,}5 \cdot \text{ATR}_{15\text{m}, t-1}$, **atau**
3. Retracement dari puncak episode $> 0{,}65$ setelah melewati fase `EXPANSION` (atau setelah `EXHAUSTION` + 10m tanpa *new extreme*).


* **Atribut wajib per trigger di dalam episode:** `trigger_rank` (`1, 2, 3...`), `is_first_trigger` (`bool`), `first_trigger_family`, `entry_lag_sec = (t - t_first)/1000`, dan `entry_lag_atr = s(P_trig - P_first)/ATR_15m`.

### 3. Persamaan Operasional Fase (100% Kausal, Referensi $[t-W, t-1]$)

Gunakan metrik dasar yang sudah tersedia dari kline `1m/5m/15m` + `takerBuyQuote` (`raw[10]` di `stream_engine.py`):

* $\text{CR}_{15\text{m}} = \dfrac{\text{ATR}_{15\text{m}}(14)}{\text{Med}_{96}(\text{ATR}_{15\text{m}})}$ *(rasio kompresi relatif 24 jam)*
* $\text{Ext}_{\text{leg}} = \dfrac{s(C_{1\text{m}, t} - P_{\text{origin}})}{\text{ATR}_{15\text{m}, t-1}}$ *(jarak dari ekstrem berlawanan arah 120m kausal)*
* $\text{Chase}_{\text{ATR}} = \dfrac{s(C_{1\text{m}, t} - \text{Bound}_{s, [t-12, t-1]}^{5\text{m}})}{\text{ATR}_{15\text{m}, t-1}}$ *(jarak melewati batas breakout 1h)*
* $\text{TFI}_k = \dfrac{\sum \text{BuyQ}_k - \sum \text{SellQ}_k}{\sum \text{TotalQ}_k + \epsilon}$, $A_t = \dfrac{V_{1\text{m},t}/\text{Med}_{20}(V_{1\text{m}})}{|C_{1\text{m},t}-O_{1\text{m},t}|/\text{ATR}_{1\text{m},t-1}+0{,}05}$


* $\text{WickOpp}_{s,t} = \dfrac{\text{sumbu penolakan berlawanan } s}{H_t - L_t + \epsilon}$, $\text{ER}_{15\text{m}, 12} = \dfrac{|C_{t-1}-C_{t-13}|}{\sum_{j=1}^{12}|C_{t-j}-C_{t-j-1}|+\epsilon}$

| Fase (Prioritas Atas → Bawah) | Syarat Operasional Kausal (Arah $s \in \{+1,-1\}$) | Transisi Diizinkan | Mapping Keluarga R7 | Endpoint Primer (*Pre-Registered*) |
| --- | --- | --- | --- | --- |
| **`EXHAUSTION`** *(prioritas 1)* | $\text{Ext}_{\text{leg}} \ge 2{,}2 \ \land\ A_t \ge 2{,}8 \ \land\ \text{WickOpp}_{s,t} \ge 0{,}45 \ \land\ \left(s\cdot\text{TFI}_{1\text{m},t} \le -0{,}10 \lor s\cdot\Delta\text{TFI}_{3\text{m}} \le -0{,}25\right)$ | Dari `EXPANSION`, `CONTINUATION`, atau langsung dari `IGNITION` (lompatan!) → `IDLE` atau balik episode baru `-s` | `EXHAUSTION`, `FLOW_REVERSAL` (counter-trend) | **`GivebackSaved`** pada posisi aktif (bukan entry baru!) |
| **`FAILED_BREAK`** *(terminal kontrol)* | Pernah `IGNITION` dalam `15m` terakhir, lalu 2 bar `1m` berturut tutup kembali di dalam `Bound_s` dengan `s*TFI_5m < 0` | Dari `IGNITION` → `IDLE` (juga dicatat sebagai kandidat *fake-break*) | Evaluasi kualitas `EARLY_BREAK` / `COILED_BREAK` | `FalseIgnitionRate` |
| **`CONTINUATION`** | Pernah mencapai impuls $L \ge 1{,}5\ \text{ATR}_{15\text{m}}$ (dalam 4h), pullback $R_{\text{pb}} = \frac{s(P_{\text{peak}} - P_{\text{pb}})}{L} \in [0{,}15,\ 0{,}50]$, reclaim `EMA21_5m` / `AVWAP_origin`, `s*TFI_15m >= +0,08` & `s*(TFI_5m - TFI_15m) > 0` | Dari `EXPANSION` → `EXHAUSTION` / `IDLE` | `RUNNER_RECLAIM`, `SWEEP_RECLAIM` (with-trend) | `gross_matched_excess` & `net_return@0,20%` **`240m`** |
| **`EXPANSION`** | $\text{Ext}_{\text{leg}} > 1{,}5 \ \land\ \text{ER}_{15\text{m}, 12} \ge 0{,}35 \ \land\ s\cdot\text{TFI}_{15\text{m}} \ge +0{,}15$ (tanpa syarat `EXHAUSTION`) | Dari `IGNITION` → `CONTINUATION` / `EXHAUSTION` | Monitoring kelanjutan aktif | `P(hit 8% |
| **`IGNITION`** | Breakout kausal `s*(C_5m - Bound_s) > 0` **dan** `Ext_leg <= 2,0` **dan** `Chase_ATR <= 0,65` **dan** `RVOL_5m >= 1,8` **dan** `s*TFI_5m >= +0,20` | Dari `PRE_MOVE` atau `IDLE` → `EXPANSION` / `FAILED_BREAK` / `EXHAUSTION` | `EARLY_BREAK`, `COILED_BREAK` | `gross_matched_excess` & `net_return@0,20%` **`60m`** |
| **`PRE_MOVE`** *(watch only)* | $\text{CR}*{15\text{m}} \le 0{,}80 \ \land\ \text{ATR}*{15\text{m}}% \ge 0{,}35% \ \land\ | \text{Ext}_{\text{leg}} | \le 1{,}0 \ \land\ \text{RVOL}*{15\text{m}} \in [1{,}15, 2{,}50] \ \land\ \left(s\cdot\text{TFI}*{15\text{m}} \ge 0{,}12 \lor s\cdot\Delta\text{TFI}_{5\text{m}} \ge 0{,}18\right)$ | Dari `IDLE` → `IGNITION` / `IDLE` |

*(Hysteresis anti-flapping: perpindahan ke `EXHAUSTION` atau `FAILED_BREAK` membutuhkan minimal 1 bar `1m` tertutup; `PRE_MOVE → IDLE` hanya setelah 15m tanpa syarat kompresi/flow atau jika `|Ext_leg| > 1,2`.)*

---

## B. Target Ladder (`3%, 5%, 8%, 10%, 15%, 20%+` × Dual Barrier)

Dievaluasi per **episode unik** (`is_first_trigger = 1` dan per trigger mentah `r8_raw_triggers`) untuk arah `LONG` ($s=+1$) dan `SHORT` ($s=-1$) terpisah pada horizon $H \in \{30\text{m}, 60\text{m}, 120\text{m}, 240\text{m}, 480\text{m}\}$.

1. **Resolusi intrabar wajib:** Gunakan `High`/`Low` bar `1m` setelah harga entry. Jika target dan barrier tersentuh pada **menit yang sama**, asumsikan **barrier kena lebih dulu (`ADVERSE_FIRST`)**.
2. **Dual Adverse Barrier (disimpan terpisah di kolom `barrier_mode`):**
* **`FIXED_3PCT`** (kontinuitas audit lama): $B_{\text{fix}} = -0{,}03$ seragam untuk seluruh $\theta \in \{3, 5, 8, 10, 15, 20\}\%$ — menjaga urutan *nested* $Y_{20} \le Y_{15} \le Y_{10} \le Y_8 \le Y_5 \le Y_3$.


* **`ATR_SCALED`** (eksperimen terpisah): $B_{\text{atr}} = -\text{clip}(1{,}5 \cdot \text{ATR}_{15\text{m}}\%,\ 1{,}0\%,\ 5{,}0\%)$ — dipasangkan dengan target persen $\theta$ **dan** target ternormalisasi $\kappa \in \{1{,}5,\ 3,\ 5,\ 8\}\times\text{ATR}_{15\text{m}}$.


3. **Tangga Bersyarat (*Conditional First-Passage*):**
Hitung bukan hanya probabilitas tanpa syarat $P(\theta \text{ sebelum } B)$, tetapi juga:
* $P(8\% \mid \text{sudah capai } 3\%,\ \text{belum kena } B)$
* $P(15\% \mid \text{sudah capai } 8\%,\ \text{belum kena } B)$
* $P(20\% \mid \text{sudah capai } 15\%,\ \text{belum kena } B)$
Catat juga **`time_to_hit_min`**, **`bucket_kecepatan`** (`SHOCK <= 30m`, `SCALP 30–120m`, `RUNNER 2–8h`), dan **`entry_offset_ratio`** $= \dfrac{s(P_{\text{entry}}-P_{\text{origin}})}{s(P_{\text{peak}}-P_{\text{origin}})}$.



---

## C. Exit Engine & Estimasi Latensi Entry Manual (`eval_r8.py`)

Dijalankan **batch pasca-sesi** (bukan di *receive loop*) di atas entry `NEXT_1M_OPEN` (jalur `PATH`) serta `quote_t0`, `quote_t15s`, `quote_t30s` (jalur `BOOK`). Parameter $a = \text{ATR}_{15\text{m}, t_0}$ pada harga entry $P_e$:

| Policy ID | Aturan Keluar Kausal (Eksekusi `open t+1`, *Adverse-First*) |
| --- | --- |
| **`E0_HOLD`** | Keluar di `close` horizon $H$ (pembanding). |
| **`E1_FIXED_TPSL`** | SL $-1{,}5a$, TP $+2{,}5a$ *(tambah varian `E1_FIX35`: SL `-3%`, TP `+5%` bila ingin selaras `FIXED_3PCT`)*. |
| **`E2_PARTIAL_TRAIL`** | Tutup **50%** di $+2{,}0a$ → kunci SL sisa di $P_e(1 + s\cdot 0{,}0022)$ (BE + biaya 20 bps + buffer 2 bps) → *Chandelier trail* sisa $2{,}5a$ dari `BestClose` tertutup. |
| **`E3_EXH_PROTECT`** | Sama dengan `E2`, **plus** jika sisa posisi berprofit $\ge +1{,}0a$ dan state episode masuk `EXHAUSTION`, tutup seluruh sisa di `open t+1`. |
| **`E4_TIME_STOP`** | Sama dengan `E2`, **plus** jika pada $t = t_0 + 0{,}30 H$ belum pernah menyentuh `MFE >= 0,75a`, keluar lebih awal di `open t+1`. |

**Metrik Wajib per Policy:**

* `realized_gross`, `realized_net@0.10/0.20/0.35%`, `MFE`, `MAE` (persen dan kelipatan $a$).
* `giveback = MFE - realized_gross` dan **`giveback_saved = giveback(E2) - giveback(E3)`**.
* **`capture_ratio = realized_gross / MFE`** — wajib laporkan dua angka: (1) rata-rata seluruh trade yang punya `MFE >= 0,5%`, dan (2) rata-rata *unconditional* `sum(realized_gross) / sum(MFE)` agar tidak bias *survivorship*.
* Tag perilaku harga: `HELD` (`ret_H >= 0,65·MFE`), `FADED` (`0 < ret_H < 0,65·MFE`), `BRIEF` (`MFE >= 1,0a` lalu `ret_H <= 0`), `WICK_ONLY` (`MFE_intrabar >= 1,0a` tetapi tak ada `close_1m` yang mencapai `0,5a`).

**Estimasi Keterlambatan Entry Manual (Ringan — 0 Request REST Baru):**

* Saat trigger masuk jalur `BOOK` di `t0`, tambahkan `(episode_id, symbol, dir_sign, t0, P_ask_or_bid_t0)` ke antrean `deque` kecil di memori (`pending_quote_probes`, otomatis terhapus di `t0 + 65s`).
* Saat jam melewati **`t0 + 15s`**, **`t0 + 30s`**, dan **`t0 + 60s`**, baca `best_book` yang sudah ada di `stream_engine.py` (`ask` untuk `LONG`, `bid` untuk `SHORT`):



$$\text{ManualSlip}_{\Delta} = s \cdot \frac{P^{\text{book}}_{t_0+\Delta} - P^{\text{book}}_{t_0}}{P^{\text{book}}_{t_0}}, \qquad \text{ChaseDelay}_{\Delta} = \frac{\text{ManualSlip}_{\Delta}}{\text{ATR}_{15\text{m}}\%}$$


* Catat **`limit_mid_fill_60s`** (bernilai `1` hanya jika dalam 60 detik harga berlawanan arah menyentuh kembali `mid_t0` — dipakai menguji *adverse selection* pada kasus `SUB_FEE_EDGE` seperti `PURE_INV SHORT 60m`!).
* Pisahkan `entry_delay_reason`: jika `best_book` sudah stale (`age > 5s`) di `t0+15s`, tulis `PROBE_STALE`, jangan isi harga terakhir yang menipu.

---

## D. Market Intelligence, *Same-Minute Control*, & Pemisahan Mekanisme

### 1. Pemisahan `NO_TRIGGER` vs `NOT_EVALUATED` vs `DATA_UNAVAILABLE` + *Exact Timestamp Control*

Jangan pakai *null panel* 15-menitan sebagai satu-satunya kontrol. Gunakan **skema 2 lapis hemat resource**:

* **Saat live (hanya ~150 KB/hari):** Pada setiap menit bar `1m` tertutup (`minute_ts`), simpan 1 baris terkompresi `r8_coverage_compact(minute_ts, universe_hash, bitmask_blob_zlib)` yang merekam kode 2-bit per simbol `CRYPTO`:
* `00` = `NO_TRIGGER` (seluruh data siap, formula benar-benar dievaluasi, hasil negatif)
* `01` = `TRIGGERED`
* `10` = `NOT_EVALUATED` (dalam cooldown / di luar top-N WS / kontrak `TRADIFI` off-hours)
* `11` = `DATA_UNAVAILABLE` (gap `1m`, stale quote, `< 220` bar kline)




* **Saat evaluasi pasca-sesi:** Untuk setiap trigger pada menit persis **`t0`**, tarik dari `candles_1m` seluruh koin `CRYPTO` yang berstatus `00 (NO_TRIGGER)` **pada menit `t0` yang sama** (*leave-one-out* — boleh tambah `01` khusus untuk indeks pasar luas, tapi **hanya `00`** untuk *matched-peer control*!). Hitung *peer pool* $\mathcal{P}_{t_0, i}$: kuintil `ATR_15m%` sama × tertil `qvol_24h` sama × tanda `r_prev30m` sama.

### 2. Regime, `BTC_SHOCK`, `RS`, & Dekomposisi Alpha 4-Lapis

* **Regime 2D kausal ($\le t-1$):**
* Arah BTC: `BULL` ($r_{\text{BTC},W} > +0{,}8\sigma_W \land \text{ER}_W \ge 0{,}30$), `BEAR` ($r_{\text{BTC},W} < -0{,}8\sigma_W \land \text{ER}_W \ge 0{,}30$), selain itu `RANGE`.
* Volatilitas: $\text{RV}_{\text{ratio}} = \text{ATR}(14)/\text{Med}_{7\text{d}}(\text{ATR}(14))$ (`CALM < 0,75`, `NORMAL 0,75–1,35`, `VOLATILE > 1,35`).


* **`BTC_SHOCK`:** $Z^{\text{BTC}}_k = r_{\text{BTC}, k}/\text{ATR}_{\text{BTC}, k}(14)$, $k \in \{5\text{m}, 15\text{m}\}$ → `SHOCK_WITH` ($sZ > +1{,}5$), `SHOCK_AGAINST` ($sZ < -1{,}5$), `NEUTRAL`.
* **Beta-Shrunk Relative Strength (kausal $W = \max(120\text{m}, 3H)$):**

$$\hat{\beta}_i = \text{clip}\!\left(0{,}7\,\frac{\text{Cov}(r_i, r^{\text{med}}_{\text{CRYPTO}})}{\text{Var}(r^{\text{med}}_{\text{CRYPTO}})+10^{-10}} + 0{,}3,\ 0{,}2,\ 2{,}5\right), \qquad \text{RS}^{\beta}_{i,k} = s_i\left(r_{i,k} - \hat{\beta}_i\,r^{\text{med}}_{\text{CRYPTO},k}\right)$$


* **4-Lapis Profitabilitas Wajib (mencegah salah diagnosis `SUB_FEE_EDGE`):**
1. `gross_return` → 2. `gross_beta_alpha` → 3. `gross_matched_excess` → 4. `net_return@0.20%` (plus `fill +15s`).
Klasifikasi otomatis: **`NO_EDGE`** (`gross_matched <= 0`), **`SUB_FEE_EDGE`** (`gross_matched > 0` tapi `net@0,20% <= 0`), **`TRADABLE_EDGE`** (`gross_matched > 0` & `net@0,20% > 0` & `top-3 excluded > 0` & `N_clusters_15m >= 30`).



### 3. Label Pasca-Outcome: `SQUEEZE` vs `CONTINUATION` vs `WICK_AND_FADE`

*(Hanya untuk atribusi hasil/diagnostik setelah horizon selesai — **dilarang** dipakai sebagai fitur entry!)*

* **`SQUEEZE_ACTUAL`:** `MFE >= 1,5·a` **dan** `coverage['liquidations'] == True` **dan** $\text{LIR}_{\text{opp}, 5\text{m}} > 0{,}05$ dari `!forceOrder@arr`. *(Tanpa coverage WS likuidasi, beri label terpisah **`SQUEEZE_PROXY`** bila $\Delta\text{OI}_{15\text{m}} \le -1{,}5\%$ dan $-s\cdot\text{FR}_{8\text{h-eq}} \ge 0{,}03\%$ — **tidak** pernah memakai `#20`!)*


* **`CONTINUATION_CLEAN`:** `MFE >= 1,5·a`, `ret_end >= 0,60·MFE`, `retrace_max <= 0,40`, `ΔOI_15m >= +0,5%`.
* **`WICK_AND_FADE`:** `MFE >= 1,0·a`, `ret_end <= 0,20·MFE`, dan porsi menit `close` di atas `0,5·MFE` $\le 20\%$ dari horizon.
* **`ADVERSE_FAIL`:** menyentuh barrier $B_{\text{atr}}$ sebelum `MFE >= 1,0·a`.
* **`DEAD_CHOP`:** seluruh kasus lain (`MFE < 1,0·a` dan `MAE < B_atr`).

*(Normalisasi funding tetap wajib: $\text{FR}_{8\text{h-eq}} = \text{FR}_{\text{raw}} \times \frac{8}{N_{\text{interval, jam}}}$, dan pisahkan `rateType == 'Special'` untuk dividen saham `TRADIFI`.)*

---

## E. Verifikasi Sumber & Rancangan Backtest Historis Swing (`4h–7d`)

### 1. Hasil Verifikasi Endpoint & Arsip Resmi Binance (Desember 2026)

| Sumber / Endpoint | Limit & Bobot | Retensi Historis & Skema Kunci | Catatan Kritis / Jebakan Teknis |
| --- | --- | --- | --- |
| **`GET /fapi/v1/klines`** (`4h`/`1d`/`1h`) | Max `limit=1500`; weight: `[1,100)=1`, `[100,500)=2`, `[500,1000]=5`, `>1000=10`; IP limit `2.400 weight/menit` | Multi-tahun penuh; 1 call `4h` = **250 hari**, `1d` = **4,1 tahun**. Kolom `raw[10]` berisi *taker buy quote* → `TFI_4h/24h` langsung tersedia!

 | Aman ditarik via `rest_guard.py` (mis. 150 pair × 15 weight = 2.250 weight, ~1,5–2 menit) |
| **`GET /fapi/v1/fundingRate`** | Default `500`, max **`1.000`** baris/call; **`500 req/5 menit/IP`** dibagi dengan `/fapi/v1/fundingInfo` | Tanpa batas 30 hari (paging `startTime`). Memuat field **`rateType`** (`Regular` vs `Special` dividen saham sejak 23 Jul 2026) | Jangan hitung funding `Special` ke *crypto*; hitung `interval_jam` aktual antar-settlement (`1h/4h/8h`) untuk biaya *carry*! |
| **`GET /futures/data/openInterestHist`**, `takerlongshortRatio`, `topLongShortPositionRatio` | Default `30`, max **`500`** baris/call; **`1.000 req/5 menit/IP`** | **Keras: hanya 30 hari terakhir**. Pada `4h`, 30 hari = 180 baris (1 call/simbol) | Sejak 14 Agu 2026 `contractType` menjadi opsional (bila kosong, mengembalikan gabungan semua tipe kontrak) — **selalu kirim `contractType=PERPETUAL`**! Selaraskan dengan cap lokal `rest_guard.py` (750 req/5m)

 |
| **`GET /fapi/v1/tradingSchedule`** | Endpoint jadwal pasar resmi (`REGULAR`/`NO_TRADING`) | Jendela **7 hari ke belakang & 7 hari ke depan** (mencakup equity & FX sejak Jun–Sep 2026) | Pakai untuk memfilter `TRADIFI`, bukan *hardcode* akhir pekan |
| **`data.binance.vision/data/futures/um/daily/metrics/<SYMBOL>/`** | Arsip file ZIP CSV harian (tidak memakan kuota REST API!) | Data **5-menitan** (288 baris/hari) >30 hari & mencakup kontrak *delisted*. Kolom: `create_time, symbol, sum_open_interest, sum_open_interest_value, count_toptrader_long_short_ratio, sum_toptrader_long_short_ratio, count_long_short_ratio, sum_taker_long_short_vol_ratio` | Lisensi **`CC BY-NC-SA 4.0`** (gratis untuk riset pribadi non-komersial). **Caveat wajib:** tidak terdokumentasi di README resmi, file lama pernah di-*republish* / berubah, laporan *checksum mismatch* di beberapa simbol, dan semantik `create_time` (instant vs ujung interval) perlu cross-check! |

### 2. Arsitektur Backtest Offline Swing (PC Tidak Perlu Menyala 7 Hari)

* **Dua track wajib sebelum percaya hasil OI multi-bulan:**
1. **`S-PARITY` (30 hari terakhir):** Tarik `GET /futures/data/openInterestHist` (`period=4h, contractType=PERPETUAL`) lalu bandingkan dengan agregasi `4h` dari `data.binance.vision/daily/metrics`. Pastikan *alignment* timestamp `create_time` tidak menyebabkan *look-ahead* 1 bar (pakai nilai terakhir $\le$ `close_time_4h`).
2. **`S-CORE` (12–18 bulan, top 100 pair `CRYPTO`):** Gabungkan `klines 4h/1d` + `fundingRate` (`Regular` only) + agregasi `4h` `daily/metrics`. Penyimpanan lokal kompak: **~30–60 MB** di `swing_history.sqlite` (jangan simpan CSV 5m mentah setelah teragregasi!). Unduhan *resumable* + verifikasi `.CHECKSUM` (catat simbol gagal ke `checksum_warn`, jangan blokir proses).


* **Dua formula Swing (tanpa indikator populer/lagging tambahan):**
* **`S1_COIL_BREAK`:** $\exists k \in \{1..6\}: \text{ATR}_{4\text{h},t-k}(14)/\text{Med}_{60}(\text{ATR}_{4\text{h}}) \le 0{,}75$ $\land$ breakout kausal `Donchian_20` `[t-20, t-1]` $\land$ `RVOL_4h >= 1,5` $\land$ $\Delta\text{OI}_{24\text{h}} \ge +3\%$ $\land$ $s\cdot\text{TFI}_{24\text{h}} \ge +0{,}05$ $\land$ $\text{RS}^{\beta}_{24\text{h}} > 0$.
* **`S2_TREND_PULLBACK`:** $s(C_{4\text{h}} - \text{EMA200}_{4\text{h}}) > 0 \land s(\text{EMA50}_{4\text{h}} - \text{EMA200}_{4\text{h}}) > 0 \land \text{ER}_{1\text{d}, 14} \ge 0{,}30$ $\land$ pullback ke `EMA21_4h`/`AVWAP_7d` ($\pm 0{,}5\,\text{ATR}_{4\text{h}}$) dengan $\Delta\text{OI}_{24\text{h}} \le 0$ $\land$ reclaim `4h` dengan $s\cdot\text{TFI}_{4\text{h}} \ge +0{,}05$.


* **Veto, Biaya & Validasi:**
* Veto: $s\cdot\text{FR}_{8\text{h-eq}} > +0{,}055\%$; $|r_{24\text{h}}| > 4{,}0\,\text{ATR}_{1\text{d}}$; `qvol_24h < $10M`; umur `< 200` bar `4h` (`NEW_LISTING`).
* Biaya: **`0,20%` round-trip + akumulasi funding aktual** $c_{\text{fund}} = s \sum_{\tau \in (t_0, t_{\text{exit}}]} \text{FR}_{\tau,\text{Regular}}$.
* Entry `open 4h t+1`; SL `-1,8·ATR_4h`; Exit `E2` (50% di `+2,5·ATR_4h`, *Chandelier trail* `3,0·ATR_4h` maks `7d`, *time-stop* `48h` bila `MFE < 0,75·ATR_4h`).
* **Purged Split:** Sisipkan **embargo minimal 7 hari (42 bar `4h`)** di antara *discovery* dan *validation/holdout* agar outcome `7d` tidak bocor. Catat peringatan *survivorship bias* jika koin *delisted* belum dimasukkan.


* **Pemakaian Harian (`SWING-SYNC.bat`):** Cukup jalankan 1–2×/hari saat PC menyala; skrip hanya menarik delta bar `4h/1d` tertutup, funding terbaru, dan OI `4h` terbaru (`< 30 detik`).

---

## F. Struktur Data Minimal & Isolasi Storage

Gunakan **2 file SQLite terpisah** agar R08 produksi dan R7 tidak pernah terganggu atau terkena *database locked*:

**1. `research_r8.sqlite` (ringan, *write-only append* saat live)**

```sql
r8_raw_triggers (
  trigger_id PK, session_id, symbol, family, direction, ts_ms,
  lane,                -- 'PATH' | 'BOOK'
  price_ref, next_1m_open, book_bid_t0, book_ask_t0, spread_pct,
  atr15m_pct, qvol24h, tfi_5m, tfi_15m, rvol_5m, oi_d15m, fr_8h_eq,
  ws_liq_cov, lir_opp_3m, btc_z5, btc_z15, regime_2d, cohort,
  episode_id, trigger_rank, is_first_trigger, entry_lag_sec, entry_lag_atr
)
r8_episodes (
  episode_id PK, session_id, symbol, direction, anchor_ts_ms,
  anchor_price, first_family, first_ts_ms, max_phase,
  peak_price, peak_ts_ms, closed_ts_ms, close_reason
)
r8_lifecycle_transitions (
  id PK, episode_id, ts_ms, from_phase, to_phase, trigger_family,
  ext_leg_atr, cr_15m, chase_atr, a_t, wick_opp, er_15m
)
r8_quote_probes (
  trigger_id PK, ts_t0, ask_t0, bid_t0,
  bid_t15s, ask_t15s, age_t15s_ms,
  bid_t30s, ask_t30s, age_t30s_ms,
  bid_t60s, ask_t60s, limit_mid_fill_60s, probe_status
)
r8_coverage_compact (
  minute_ts PK, universe_version, symbol_count, bitmask_zlib BLOB
)

```

**2. `swing_history.sqlite` (offline, ~30–60 MB/tahun untuk 100 pair)**

```sql
swing_bars        (symbol, tf, open_ts PK, o, h, l, c, vol, qvol, taker_buy_q)
swing_metrics_4h  (symbol, close_ts PK, oi, oi_usd, top_pos_ls, taker_ls, source, checksum_ok)
swing_funding     (symbol, funding_time PK, rate, rate_type, interval_hours)
swing_sync_state  (symbol, dataset PK, last_ts, updated_at, last_error)

```

---

## G. Prioritas Implementasi Paralel (Langsung Dikerjakan, Tanpa Saling Menunggu)

Bagi menjadi **3 jalur independen** agar bisa dikerjakan bersamaan oleh ChatGPT, AI lokal, atau sesi kode berbeda pada PR #26 (R08 & R7 tidak disentuh):

| Prioritas | Jalur Kerja Paralel | Modul Baru | Estimasi & *Definition of Done* |
| --- | --- | --- | --- |
| **P0** | **Jalur 1 — R8 Live Writer** | `r8_shadow.py` (+ hook baca-saja dari output R7 & `best_book` `stream_engine.py`) | Simpan `r8_raw_triggers`, `r8_episodes`, `r8_lifecycle_transitions`, `r8_quote_probes` (`t0/+15s/+30s/+60s`), dan `r8_coverage_compact` ke `research_r8.sqlite`. **DoD:** 1 test unit *lifecycle branching + hysteresis + probe stale + bitmask round-trip*, 0 perubahan di tabel R08/R7, CPU/RAM ekstra minimal. |
| **P1** | **Jalur 2 — R8 Batch Evaluator** | `eval_r8.py` (offline, baca `research_r8.sqlite` + `candles_1m`) | Hitung *target ladder* (`3–20%+` × `FIXED_3PCT` & `ATR_SCALED`, `ADVERSE_FIRST`), `E0–E4`, `capture_ratio`/`giveback`, *same-minute control* `NO_TRIGGER`, *beta-shrunk alpha*, klasifikasi `NO_EDGE / SUB_FEE_EDGE / TRADABLE_EDGE`, & label `SQUEEZE_ACTUAL / SQUEEZE_PROXY / CONTINUATION_CLEAN / WICK_AND_FADE`. **DoD:** dapat diuji langsung pada 1 sesi R7/R8 tanpa menunggu 24h baru. |
| **P2** | **Jalur 3 — Swing Backfill** | `swing_backfill.py` + `SWING-SYNC.bat` | Tarik `klines 4h/1d` + `fundingRate` (`Regular`/`Special`) + `openInterestHist` (`contractType=PERPETUAL`) + `data.binance.vision/daily/metrics` (resumable + cek `.CHECKSUM`), lalu jalankan uji **`S-PARITY`** 30 hari. **DoD:** *zero look-ahead* antara `create_time` dan `close_time_4h`. |
| **P3** | **Jalur 3 — Swing Backtest** | `swing_backtest.py` | Jalankan `S1_COIL_BREAK` & `S2_TREND_PULLBACK` di `S-CORE` 12–18 bulan dengan *funding* kumulatif aktual + *purged split 7d* + *benchmark equal-weighted crypto hold*. **DoD:** laporan terpisah `LONG`/`SHORT` & lintas rezim `BULL/BEAR/RANGE`. |
| **P4** | **Prospektif Multi-Rezim** | 1 sesi normal per rezim | Jalankan R7 + R8 bersamaan pada minimal **3 rezim berbeda** (`BULL`, `BEAR`, `RANGE`) — tidak mempromosikan/membunuh formula hanya dari 1 sesi. |

**Checklist cepat untuk AI lokal Anda (audit commit R8 berikutnya):** pastikan `r8_coverage_compact` tidak mencampur `NOT_EVALUATED` ke dalam pool `NO_TRIGGER`; pastikan `quote_probe` memakai `ask` untuk `LONG` dan `bid` untuk `SHORT` (bukan `last_trade`); pastikan `swing_funding` membuang `rateType == 'Special'`; dan pastikan tidak ada satu pun formula R8 yang melakukan *write* ke SQLite di dalam *receive loop* `stream_engine.py`.
