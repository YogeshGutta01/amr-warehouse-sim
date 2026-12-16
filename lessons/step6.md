# Step 6: Running the warehouse like a manager

Three tools a real fleet manager relies on: **alerts**, a **layout editor** and **order management**.

## A. Alerts, bottlenecks and the traffic heatmap: `alerts.py`

![traffic heatmap](step6-heatmap.jpg)

Nobody can watch 20 robots at once, so `Monitor` watches for you. Once per simulated second it notes where every robot is, whether it has a job, and whether it **wants to move but can't**. From that it raises alerts, most serious first:

| Alert | What it usually means |
| --- | --- |
| ⛔ All pre-wrap STPs full | The wrap side is the bottleneck: pickers can't drop pallets |
| ⚠ Pre-wrap STPs 80% full | The wrapper is falling behind |
| ⚠ Inbound locations full, pallets still on the truck | Putaway can't keep up |
| ⚠ Buffer 80% full / Storage 95% full | Not enough storage for the inbound rate |
| ⚠ N pick tasks waiting | Not enough pickers, or held back by full STPs (the alert says which) |
| ⛔ / ⚠ Robot battery low | Below 12%, or below 25% and not charging |
| ⚠ Robot blocked for 15 s+ | A traffic jam; click the alert to see where |
| ⚠ Robot type 90%+ busy for 10 minutes | Add robots of that type |
| ⚠ Congestion near row R, col C | Robots keep waiting for each other in that area |
| ℹ Robots idle for 5+ minutes | More robots of that type than you need |

An alert is **colour + icon + word** (⛔ Critical, ⚠ Warning, ℹ Info), so it's readable without colour. Click an alert that points at a place, and the map circles it.

**Heatmaps.** The *Overlay* menu above the map colours every cell by how many seconds robots spent there **while driving** (traffic) or **while waiting** for another robot (congestion). More orange = more seconds. Parked and working robots don't count, so the hot cells are your busiest roads. A congestion hotspot is where a wider aisle, a one-way rule or a different parking spot would help.

Try it: set `wrap_seconds` to 90 in `layouts/big.json`. Within about 15 minutes, watch the alerts walk the problem back through the warehouse: pre-wrap STPs fill, then pick tasks pile up, then pickers sit idle waiting for an STP.

## C. The layout editor: `dashboard/editor.html` and `layout_tools.py`

![layout editor](step6-editor.jpg)

Open it from the dashboard header (**Layout editor ↗**), or go to http://localhost:8000/editor.html.

- **Paint** with any tool: racks, buffer, lanes, inbound locations, dock doors, STPs, the wrapper, chargers and parking. **Shift-drag** fills a rectangle. With the **lane** tool, drag the way robots should drive and the arrows follow your mouse.
- **Select / move**: drag a box around a block (a rack row, the buffer, a group of STPs or parking spots), then drag the block somewhere else. *Duplicate* copies it next to itself. **Ctrl/⌘-Z** undoes.
- **This layout** counts storage locations, buffer spots, STPs, robots and chargers as you edit.
- **Check** runs on the server half a second after each change. It lists anything that would stop the layout working (no wrapper, no chargers...), and it **flood-fills from the parking spots** to find stations, storage locations or parking that robots can't reach. Those are outlined in red. You can only save a layout that passes.
- **Save** writes `layouts/<name>.json`. **Run in dashboard** restarts the live fleet on it.
- **Compare saved layouts**: tick up to 4, choose how many minutes, and each one is simulated with the same settings and random seed. The table shows orders per hour, pallets wrapped, waiting time and how busy each robot type was.

An example comparison: `big-4-wrap.json` is `big.json` with two extra wrap robots. Over 20 minutes, wrap robots went from 68% to 37% busy and wrapping rose from 66 to 72 pallets an hour. Orders per hour stayed about the same, so at today's order rate the wrap robots weren't the real limit yet.

## D. Order management: `orders.py` and the Customer orders panel

![orders panel](step6-orders.jpg)

Until now the simulator invented **pick tasks** directly. Real warehouses start from **customer orders**: "Acme wants 2 cases of SKU-0042 and 1 of SKU-0107, urgently, within 15 minutes". The fleet manager turns orders into pick tasks and then follows each order until it ships.

**Items.** Every storage location holds one item (SKU). `SKU-0001` is the first location along the racks and `SKU-1000` is the last, so an order line tells the picker exactly where to go.

**An order's journey.** Each step is recorded with the simulated time it happened:

    waiting -> queued (in a pick task) -> picking -> on pre-wrap STP -> wrapping -> waiting for truck -> shipped

The robots don't know about orders. Each pallet remembers its pick task, and each pick task remembers its orders. When a robot or the wrapper moves a pallet, `ops.py` calls `book.event(orders, "wrapping")` and so on.

**Turning orders into pick tasks (`OrderBook.release`).**
- Waiting orders are sorted by **priority** (urgent, high, normal, low), then by **due time**.
- Several orders are batched onto one pallet. An urgent order goes out on its own pallet straight away.
- Only about 2 tasks per picker are queued ahead. Orders that are still waiting can be **re-prioritised or cancelled** right up to that moment.
- If an item is out of stock, the order waits ("waiting for stock"). The next inbound pallet goes to that location first, which is called a **backorder** refill.

**Urgent orders first, after picking too.** Wrap robots take the pre-wrap pallet with the most urgent order, not just the oldest pallet.

**The wrapper was the bottleneck.** The alerts kept saying so. Two changes made it faster:
1. A second wrap robot lifts the next pallet and waits next to the infeed, so the wrapper never waits for a robot to drive over. One wrap robot is always kept free to empty the outfeed. Otherwise both robots could wait on the wrapper while the wrapper waits on them, which is a deadlock.
2. The unwrap robot is sent while the wrapper is still wrapping, so it is already there when the pallet comes out.

Together these raised wrapping from about 75 to about 88 pallets an hour on `big.json`.

**On the dashboard**, the Customer orders card has:
- tiles for open orders, shipped, on-time %, due within 10 minutes, and late
- how many orders are at each stage right now
- **New order**: type items such as `SKU-0042 x2, SKU-0107`, plus a customer, priority and due time
- **Import CSV…**: one row per order line. Rows with the same `order_id` form one order. Rows with problems are skipped and listed. **Example CSV** downloads a sample:

      order_id,customer,sku,qty,priority,due_min
      A1001,Acme,SKU-0042,3,urgent,15
      A1001,Acme,SKU-0107,1,urgent,15

- a table with late and soon-due orders first. A waiting order's priority can be changed there, or the order cancelled. The dots show how far each order has got; hover a dot to see when it got there.
- **Download all orders (CSV)** exports every order with its times, for a spreadsheet.

`big.json` now runs in orders mode (`"order_mode": "orders"`, one random order every 10 s, due in 60 min by default). Older layouts still make random pick tasks, but orders you add or import work on any layout.
