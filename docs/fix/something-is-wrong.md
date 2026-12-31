[PitterPatter](../../README.md) › [Docs](../README.md) › Something is wrong

# Something is wrong

Find your symptom in the table. Each row says where to look.

| Symptom | Look at |
|---|---|
| A thing reads the floor above or below | Its floor odds under **Confidence** on Live (switch on **Expert** in Settings to see it). An open landing or double-height room is the usual cause. **Show floor bias** under **Floor setup** on Edit (also Expert mode) shows where each floor's prior leans; raising `floor_proximity_weight` (Tuning) trusts the nearest proxies more, and [bias fields](../expert/positioning.md) shape it place by place. |
| A thing sits a metre off the table it is on | A proxy near it may carry a calibration stretch; see [close range](../expert/positioning.md#close-range). If the proxy is on the furniture, link it to the spot. |
| A thing flips between two rooms | It is on the boundary. The room holds against small challenges by design; if it still flips, see [Tuning](../expert/tuning.md). A spot drawn over the boundary (a sofa against a wall) often fixes it. |
| Nothing is placed at all | Fewer than three proxies hear it, or Bermuda is not tracking it. Check the proxy list on the map and the Household page. |
| A proxy shows orange on Edit | Bermuda does not report it any more: renamed, offline, or its address changed. |
| Everything on one floor is a little off | That floor's scale. Pins will tell you if it is. |

If none of that helps, or the page itself looks wrong, use **Report a problem** under **Settings → Proxies**. It opens a GitHub issue with this browser's details already filled in: versions, window size and scaling, theme, and any errors PitterPatter hit in this browser. **Copy debug info** copies the same text instead. Attach HA's diagnostics file too (Settings → Devices & services → PitterPatter → ⋮ → Download diagnostics). It has counts and timings only, no names, addresses or plan: whether the positioning cycle runs and how long it takes, its last error, and how long since each kind of thing was heard and last moved.
