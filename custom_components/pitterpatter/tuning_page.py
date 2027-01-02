"""What the Tuning page shows: its groups, and in each the settings with their label and help, in the order drawn.

None is a setting with no text yet. Ranges and defaults are in TUNING_SPEC (__init__.py). An add-on registers its own
(api.register_tuning).
"""
PAGE = {
    "Estimator": {
        "position_estimator": ("Position estimator", "geometric = trilateration alone; fingerprint = proxy references alone; fused = a blend of both"),
        "fingerprint_weight": ("Fingerprint share of the fix", "0 is the trilateration alone, 1 the fingerprint alone"),
        "fingerprint_floor_weight": ("Fingerprint share of floor confidence", "how much the fingerprint match counts in the floor election"),
        "fingerprint_3d_conf": ("Sure match, 3D fit", "with the fused estimator, on the 3D fit model: a fingerprint match this sure has half as much again as the share above (or the thing's own share), a less sure one less, down to nothing 0.15 below; 0 = the same share for every match"),
        "fingerprint_k": ("References averaged per fix", "the best-matching proxies whose positions are averaged"),
        "fingerprint_missing_m": ("Not heard counts as (m)", "a proxy that does not hear the thing is treated as this far away"),
        "fingerprint_ref_gain": ("Reference gain", "probe beacons hotter (<1) or cooler (>1) than the things"),
        "fingerprint_auto_gain": ("Learn reference gain from things", "walk the gain in from every match, published per fix as fp.gain"),
        "fingerprint_marks": ("Location pins as references", "each pin from the Live page is also a fingerprint reference at that point"),
        "fingerprint_marks_scope": ("Pins guide", "whose location pins place a thing: own = only its own; class = also those of things of its class (the cats share one another's); all = everyone's"),
        "distance_estimator": ("Distance estimator", "bermuda = Bermuda's smoothed distance; median = the median of the recent raw RSSI samples"),
        "median_window_secs": ("Median window (s)", "only samples newer than this feed the median"),
        "median_window_class_secs": ("Median window by class (s)", "a median window of their own for some classes of thing; a class with no entry of its own or its family's (paw, person) uses median_window_secs; set with the pitterpatter.set_tuning action"),
        "median_min_samples": ("Median minimum samples", "fewer than this falls back to Bermuda's distance"),
        "stale_interval_factor": ("Stale after (× heard gap)", "a reading is dropped this many times the gap its proxy usually hears the thing at (10 s floor, reading_max_age cap); 0 uses reading_max_age alone"),
        "range_auto_scale": ("Apply learned range scale", "multiply each thing's ranges by the scale learned from its own fits, published per fix as range_scale"),
    },
    "Solver": {
        "solver_max_receivers": ("Nearest proxies per solve", "0 uses every proxy that hears the thing"),
        "solver_max_range": ("Drop readings beyond (m)", "once three proxies remain; 0 never drops"),
        "solver_near_always": ("Always use proxies within (m)", "proxies this close count whatever the cap"),
    },
    "Rooms": {
        "zone_hysteresis": ("Room hysteresis", "off publishes the instantaneous room every cycle"),
        "zone_prob_smoothing": ("Room share smoothing", "weight on the previous cycle's room shares"),
        "zone_switch_margin": ("Room switch margin", "the lead a challenger room needs"),
        "zone_switch_secs": ("Room switch dwell (s)", "held that long before the room changes"),
        "motion_hold": ("Hold a still collar's room", "a collar with motion slots that says still keeps its room"),
        "motion_settle_secs": ("Still before holding (s)", "how long the collar must say still first, so a walk is followed"),
        "motion_hold_secs": ("Still hold gives way after (s)", "while a collar says still, another room must lead this long before the thing moves anyway"),
        "motion_settled_move_secs": ("Just settled, mostly elsewhere (s)", "in the first 5 minutes after a pet's collar goes still, its position in another room for 80 % of this long moves it there; 0 = off"),
        "motion_hold_release_m": ("Walked off a still hold (m)", "a fix this far from where the collar last said moving ends the hold; 0 = off"),
        "motion_hold_release_secs": ("Walked off after (s)", "how long the fix must stay that far first"),
        "far_move_margin": ("Far move margin", "the lead a room that is not next door needs (the larger of this and the switch margin)"),
        "far_move_secs": ("Far move dwell (s)", "held that long before jumping to a room that is not next door; 0 = no longer than any move"),
        "stationary_speed": ("Stationary below (m/s)", "slower than this counts as still"),
        "stationary_secs": ("Stationary after (s)", "still this long locks the room"),
        "zone_unlock_margin": ("Unlock outside room by (m)", "the fix must sit this far outside the locked room"),
        "zone_unlock_secs": ("Unlock after (s)", "for this long before the lock releases"),
        "zone_lock_warmup_secs": ("Lock warm-up (s)", "no stationary lock until a thing has been tracked this long since a start or a floor change"),
        "habit_margin_gain": ("Room routine", "how much the room a thing is usually in at this hour can lower or raise the lead another room needs; 0 = off; a pet tag uses it only if its class has its own value"),
        "zone_clear_secs": ("Clear move after (s)", "a fix wholly and well inside another room for this long moves the room at once, lock or not; 0 turns it off"),
        "zone_clear_inset_m": ("Clear move depth (m)", "how far in from that room's walls the fix has to be"),
        "unattended_move_secs": ("Put-down move after (s)", "a bag, laptop or case with no person's phone or watch on its floor changes room only after another room leads this long without a break; 0 turns it off"),
        "park_move_m": ("Parked move distance (m)", "a bag, laptop or case whose room has locked leaves it only when its point stays this far from where it parked; a creep over the room line no longer moves it. 0 turns it off"),
        "park_move_secs": ("Parked move after (s)", "how long the point must stay that far away before a parked thing changes room"),
        "outside_margin_m": ("Outside beyond (m)", "a fix this far beyond every room reads Outside; 0 turns it off"),
        "outside_secs": ("Outside after (s)", "for this long before it reads Outside, and back inside"),
    },
    "Spots": {
        "subzone_switch_secs": ("Spot switch dwell (s)", "a spot change waits this long"),
        "subzone_enter_prob": ("Spot entry share", "the smoothed share of the fix inside a spot needed to enter it"),
        "subzone_unlock_margin": ("Leave spot outside by (m)", "the fix must sit this far outside a spot before leaving it"),
        "subzone_lock_release_m": ("Spot lock release (m)", "how far a still thing's fix must leave its spot before the room lock stops holding it there"),
        "spot_proxy_near_m": ("Spot proxy: full within (m)", "a spot's own proxy hearing a thing this close counts fully as the thing being on the spot"),
        "spot_proxy_far_m": ("Spot proxy: nothing from (m)", "from this far the spot's proxy says nothing; between the two it fades"),
        "spot_proxy_ratio": ("Spot proxy: clearly nearest ×", "every other proxy must read this many times farther for full weight (none within 1.25×)"),
    },
    "Near-field anchor": {
        "anchor_max_m": ("Anchor within (m)", "one proxy reading closer than this can anchor the thing; 0 turns anchoring off"),
        "anchor_ratio": ("Others at least × farther", "every other proxy must read at least this many times farther"),
        "anchor_secs": ("Anchor after (s)", "the condition must hold this long"),
        "anchor_release_m": ("Release beyond (m)", "the anchor lets go once the reading opens past this"),
        "zone_anchor_inset_m": ("Anchor moves the room (m)", "an anchored thing's room is its proxy's room at once when the proxy is this far inside it; 0 turns it off"),
    },
    "Floors": {
        "floor_switch_secs": ("Floor switch dwell (s)", "a challenger floor must lead this long"),
        "floor_switch_margin": ("Floor switch margin", "the lead a challenger floor needs before that dwell starts; 0.10 holds a still thing between two near-tied floors"),
        "floor_switch_class_secs": ("Floor dwell by class (s)", "a floor switch dwell of their own for some classes of thing; a class with no entry of its own or its family's (paw, person) uses floor_switch_secs; set with the pitterpatter.set_tuning action"),
        "floor_switch_class_margin": ("Floor margin by class", "a floor switch margin of their own for some classes of thing; a class with no entry of its own or its family's (paw, person) uses floor_switch_margin; set with the pitterpatter.set_tuning action"),
        "floor_smoothing_class": ("Floor smoothing by class", "the share of the old floor odds a class keeps per 15 s (normally 0.7; lower follows a move sooner); set with the pitterpatter.set_tuning action"),
        "floor_tenure_bonus": ("Tenure bonus", "extra margin an incumbent floor earns at full tenure"),
        "floor_tenure_full_secs": ("Full tenure after (s)", "tenure is counted up to this"),
        "floor_collar_still_secs": ("Still collar keeps its floor (s)", "a pet whose collar has said still this long keeps its floor against a small lead from the proxies of another floor; a clear lead still wins after the dwell; a collar unheard for a minute does not hold; 0 = off"),
        "floor_proximity_weight": ("Proximity weight", "how much nearest-proxy proximity scales a floor's score; 0 judges the fit alone"),
        "floor_proximity_blend": ("Proximity blend", "gated = fit × ((1 − w) + w × proximity), a poor fit caps the floor; geometric = fit^(1 − w) × proximity^w, the nearest proxies can carry a floor whose fit is poor (a fix over a void)"),
        "floor_proximity_k": ("Proxies averaged for proximity", "the k nearest proxies whose distances are averaged"),
        "floor_proximity_near_m": ("Nearest proxy alone under (m)", "a floor whose nearest proxy reads under this, and at most half the nearest reading on any other floor, is scored on that proxy alone, not the average; 0 = off"),
        "habit_floor_weight": ("Floor routine", "how much the floor a thing is usually on at this hour counts in its floor election (per class on the Things page); 0 = off"),
        "habit_floor_min_share": ("Floor routine gate", "the floor routine applies only at an hour when one floor has at least this share of the thing's time; 0 = always"),
        "shadow_model": ("Shadow floor", "a second floor election beside the published one, which says where it differs and asks who is right; it changes nothing, except for the things set to the 3D fit model on the Things page: 3d leans a near-tie to the floor whose best spot explains every proxy's reading best; off = nothing runs"),
        "shadow_classes": ("Shadow floor for", "the classes of thing it runs for and gives its two floor sensors, the raw 3D floor and the 3D fit's; Pet and Bag stand for every kind of them"),
        "pressure_reference": ("House pressure sensor", "an indoor air pressure sensor that never moves; each thing given a pressure sensor of its own on the Devices page is held against it, and gets a sensor with the floor that says"),
    },
    "People": {
        "exit_quiet_secs": ("Gone out after (s)", "a person last heard in a room with an outside door reads Outside once quiet this long; 0 = off"),
        "exit_door_secs": ("Outside door opened within (s)", "where a room's outside door has a contact sensor (Edit page), someone quiet there has gone out only if an outside door was open within this long of when they were last heard; 0 = doors not asked"),
        "watch_still_secs": ("Watch left behind after (s)", "a watch that had been still this long when its owner's phone went to another room was left behind, and the phone places them; 0 = off"),
        "together_m": ("Phone with watch within (m)", "a phone this close to its owner's worn watch places them instead of the watch, because more proxies hear it; a phone shut in a room and this close to the worn watch outside it for 30 s is let out; 0 = the worn watch always places them"),
        "together_wait_secs": ("Phone left behind after (s)", "a phone further than that from the worn watch for this long was left behind, and the watch places them"),
        "together_hold": ("Watch holds the room", "while the phone and the worn watch name neighbouring rooms, the watch's room stands if they were already in it; they move once the two agree"),
        "wifi_confirm_secs": ("Wi-Fi home must last (s)", "with PitterPatter: Wi-Fi, how long Wi-Fi must say home before it starts a visit for someone Bluetooth has lost; 0 = at once"),
        "person_log_hours": ("Person log (hours)", "keep a record on disk of where each person was read and why, this long, to find out why one was wrong; 0 = off"),
    },
    "Occupancy": {
        "room_hold_secs": ("Room clears after (s)", "a room stays occupied this long after the last sign of anyone; 0 = clears with the sensors; a room can have its own on the Edit page"),
        "room_extended_secs": ("Stay is extended after (s)", "a room occupied this long reads extended; a room can have its own on the Edit page"),
        "room_sleep_hold_secs": ("Clears after while asleep (s)", "the clear-after while the room's Asleep while on entity is on; -1 = the usual one"),
        "room_extended_hold_secs": ("Clears after once extended (s)", "the clear-after once a stay is extended; -1 = the usual one"),
        "room_force_max_secs": ("Force occupied ends after (s)", "a room's Force occupied switch turns itself off after this long; 0 = never"),
        "door_hold_max_secs": ("Door hold ends after (s)", "a room held because someone is shut in lets go after this long, even if the door never opens"),
        "door_settle_secs": ("Shut in after (s)", "how long someone must keep reading in a room after its door closes to count as shut in"),
        "door_entry_grace_secs": ("Shut room closes to others after (s)", "once a door has been closed this long, nothing outside the room is moved into it"),
        "door_arrival_secs": ("Late arrival through a door (s)", "a door shut up to this long before a person's thing reached its floor does not keep it out, for this long after it arrived; pets excluded; 0 = off"),
        "door_let_in_secs": ("Let into a shut room after (s)", "a phone or watch whose position stays inside a shut room this long, though kept out, is let in; a pet only back into the room that door had shut it in; 0 = off"),
        "door_leave_secs": ("Leave a shut room after (s)", "a thing shut in a room is placed elsewhere only after other rooms have led clearly this long without a break"),
        "door_floor_margin": ("Floor lead to leave a shut room", "a thing shut in a room moves to another floor only on a lead this large, held for the time above"),
        "sensor_gone_secs": ("Repair for a missing sensor after (s)", "raise a repair when a room's sensor or door contact has been unavailable this long"),
        "sensor_stuck_secs": ("Repair for a stuck sensor after (s)", "raise a repair when a room's binary sensor has read on this long"),
    },
    "Robots and mmWave": {},   # its place: the settings are in PitterPatter: Vacuums and RADAR_TUNING
    "Calibration": {
        "calibration_target": ("Calibration writes to", "pitterpatter = a per-proxy factor in the layout; bermuda = per-scanner RSSI offsets in Bermuda"),
        "correction_close_fade": ("Fade stretch up close", "a proxy calibration stretches (factor above 1) pushes a thing lying right beside it away; fade that stretch out at short range"),
        "correction_fade_near_m": ("No stretch within (m)", "a reading this close gets none of its proxy's stretch"),
        "correction_fade_far_m": ("Full stretch from (m)", "from this far out the proxy's stretch applies in full; between the two it fades in"),
    },
    "History and display": {
        "history_hours": ("History kept (hours)", "how far back the history scrubber, the timeline and Activity reach (1 to 168)"),
        "nearest_proxy_secs": ("Nearest proxy sensor holds for (s)", "another proxy takes over the nearest-proxy sensor only after it has been the closest (by 20% if the one shown is heard too) this long without a break, or once the one shown has not been heard this long; 0 turns the hold off"),
        "stale_after_secs": ("Ghost after (s)", "a thing unheard this long is drawn faded on Live, with how long ago it was heard"),
        "away_after_secs": ("Away after (s)", "unheard this long, the Live list stops waiting for a thing and calls it away; between ghost and this it is shown where it was last seen"),
        "restore_state_secs": ("Resume after a restart within (s)", "a restart shorter than this resumes the elections; longer starts cold (raise before a host reboot)"),
        "election_log_hours": ("Election log (hours)", "keep every floor election on disk for this long (config/.cache/pitterpatter/pitterpatter_election_log, ~6 MB an hour for twenty things, gzipped to about a sixth once the hour is over) for tools/replay_floors.py; 0 = off"),
    },
}


# The settings of PitterPatter: Radar, which are there while it has an entry (api.addon_tuning).
RADAR_TUNING = [("Robots and mmWave", None, {
    # mmWave radars placed on the plan. Fusion: a thing whose
    # Bluetooth fix is within mmwave_pair_m of a radar target is placed on
    # the target. Auto pins: one target and one thing, both still for a
    # minute, is a location pin (at most one per thing per half hour).
    # Merge: targets of different radars within mmwave_merge_m are one.
    "mmwave_fusion": ((True, bool), "Place things on mmWave targets", "a thing whose Bluetooth fix is near a radar target is placed on the target"),
    "mmwave_auto_pins": ((True, bool), "Pins from mmWave", "one still target and one still thing make a location pin (at most one per thing per half hour)"),
    # Rooms: a room's occupancy sensor is on while a track is in it.
    "mmwave_rooms": ((True, bool), "Rooms from mmWave", "a room's occupancy sensor is on while a radar track is in it, device or no device"),
    "mmwave_pair_m": ((1.5, float, 0.3, 5.0), "Claim a target within (m)", "how near a thing's Bluetooth fix must be to an mmWave target to be placed on it"),
    # Two radars' targets within this of each other are one person seen by
    # both (overlapping sensors), counted and claimed once.
    "mmwave_merge_m": ((0.8, float, 0.2, 2.0), "One person within (m)", "two mmWave sensors' targets this close are one person seen by both, counted and claimed once"),
    # Tracks: the radars are read every mmwave_tick_s on their own clock, and
    # a target is followed from reading to reading. It is counted once it
    # has been seen for mmwave_verify_s (a reflection flickers and is gone),
    # and kept where the sensor lost it for mmwave_hold_s (a room's own Hold
    # instead, when it has one: someone lying still drops out of view).
    "mmwave_tick_s": ((0.5, float, 0.2, 15.0), "Read mmWave every (s)", "how often the radars are read and their tracks followed, on their own clock between cycles"),
    "mmwave_verify_s": ((2.0, float, 0.0, 30.0), "Count a target after (s)", "a target is drawn at once but counted, and claimed for a room, only once seen this long: a reflection flickers and is gone"),
    "mmwave_hold_s": ((10.0, float, 0.0, 3600.0), "Keep a lost target for (s)", "where a radar loses someone they stay, counted and their room occupied, this long; a room's own 'Stays occupied for' on the Edit page overrides it"),
})]


def add(spec, blocks, page):
    """Put an add-on's settings into ``spec`` (as TUNING_SPEC) and their texts into ``page`` (as PAGE).

    A block is (group on the page, the setting it follows, "" for the start or None for the end,
    {key: (as in TUNING_SPEC, label, help)}); a label of None: the setting has no text yet."""
    keys = [key for _, _, settings in blocks for key in settings]
    if taken := [key for key in keys if key in spec or keys.count(key) > 1]:
        raise ValueError(f"settings declared twice: {taken}")
    for group, follows, settings in blocks:
        rows = list(page.get(group, {}).items())
        at = 0 if follows == "" else next((i for i, (key, _) in enumerate(rows, 1) if key == follows), len(rows))
        rows[at:at] = [(key, None if label is None else (label, text)) for key, (_, label, text) in settings.items()]
        page[group] = dict(rows)
        spec.update({key: entry for key, (entry, _, _) in settings.items()})
