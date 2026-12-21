"""P2 scoring calibration; display and headline inputs remain separate."""
SAMPLE_M = 10.0
RADIUS_NEIGHBOUR_M = 30.0
RADIUS_MEDIAN_SAMPLES = 5
RADIUS_THRESHOLDS_M = (175.0, 100.0, 60.0, 30.0)
BUCKET_WEIGHTS = (0.0, 1.0, 1.3, 1.6, 2.0)
HEADLINE_WINDOW_MI = 2.0
METRES_PER_MILE = 1609.344
# Colorado 25-road calibration: lowest mountain 642.8, highest urban 79.5.
# Prototype Twisty 850 -> 600; density ordering is unchanged.
LABEL_THRESHOLDS = (300.0, 600.0, 1080.0, 1380.0)
LABELS = ('Relaxed', 'Flowing', 'Twisty', 'Very twisty', 'Technical')
BUCKET_COLORS = ('#9AA0A6', '#FAD33D', '#D9600B', '#A01040', '#3A0E60')
DISPLAY_RUN_MIN_M = 100.0
HAIRPIN_MIN_DEGREES = 150.0
HAIRPIN_WINDOW_M = 120.0
JUNCTION_EXCLUSION_M = 30.0
HAIRPIN_FLOOR_N = 5
SHOW_HAIRPINS = False
FLOAT_COLUMNS = ('peak_density', 'overall_density', 'score_0_100', 'best_stretch_start_m',
                 'best_stretch_end_m', 'complexity', 'scored_length_m', 'curvy_length_m')
INT_COLUMNS = ('label_step', 'hairpin_count', 'hairpin_window_count')
SCORE_COLUMNS = (*FLOAT_COLUMNS, *INT_COLUMNS)
