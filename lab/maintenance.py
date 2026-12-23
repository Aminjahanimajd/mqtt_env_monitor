"""Synthetic maintenance exercise. No field calibration or machine safety claims."""
from random import Random
from statistics import mean

HORIZON = 6
WINDOW = 10
LIMIT = 8.0


def forecast(history):
    """OLS vibration trend over past samples. Predict six one-minute steps ahead."""
    if len(history) < WINDOW:
        raise ValueError("Insufficient history")
    y = history[-WINDOW:]
    center = (WINDOW-1)/2
    slope = sum((i-center)*v for i,v in enumerate(y))/sum((i-center)**2 for i in range(WINDOW))
    return mean(y)+slope*(center+HORIZON)


def fixture(seed):
    rng = Random(seed)
    mode = ("steady", "wear", "temporary", "step")[seed % 4]
    baseline = rng.uniform(2,4)
    start = rng.randint(18,34)
    rate = rng.uniform(.14,.28)
    rows = []
    for minute in range(90):
        age = max(0, minute-start)
        drift = {"steady":0, "wear":rate*age, "temporary":max(0, 5-abs(age-10)*.5),
                 "step":6 if age>12 else 0}[mode]
        rows.append(round(baseline+drift+rng.gauss(0,.27),3))
    return mode, rows


def evaluate():
    # Fixed seeds, no training or tuning on the evaluation samples.
    scenarios = []
    for seed in range(40):
        mode, values = fixture(seed)
        points = []
        for i in range(WINDOW-1,len(values)-HORIZON):
            current = values[i]
            predicted = forecast(values[:i+1])
            actual = values[i+HORIZON]
            points.append(dict(minute=i,current=current,predicted=round(predicted,3),
                               actual=actual,alarm=predicted>=LIMIT))
        scenarios.append(dict(seed=seed,mode=mode,points=points))
    return scenarios


def scores(scenarios):
    scores = []
    for mode in ("steady","wear","temporary","step"):
        points = [p for s in scenarios if s["mode"]==mode for p in s["points"]]
        for field in ("current","predicted"):
            subset = [p for p in points if p["current"] < LIMIT]
            scores.append(dict(mode=mode,model=field,
                mae=round(mean(abs(p[field]-p["actual"]) for p in points),3),
                hits=sum(p[field]>=LIMIT and p["actual"]>=LIMIT for p in subset),
                missed=sum(p[field]<LIMIT<=p["actual"] for p in subset),
                false=sum(p[field]>=LIMIT>p["actual"] for p in subset)))
    return scores
