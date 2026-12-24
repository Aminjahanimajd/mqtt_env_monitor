"""UCI 447 vibration, fixed six-second horizon with disjoint windows."""
import hashlib
import json
from urllib.request import urlretrieve
import zipfile

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge

URL = "https://archive.ics.uci.edu/static/public/447/condition+monitoring+of+hydraulic+systems.zip"
SHA = "24128aad2ee45eea7e6b63ebbd9992cdf25d0483a2cebefbfc13bc69079af1f2"


def forecast(root, archive):
    if not archive.exists():
        urlretrieve(URL, archive)
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream,"sha256").hexdigest()!=SHA:
            raise ValueError("Unexpected UCI archive")
    with zipfile.ZipFile(archive) as z, z.open("VS1.txt") as stream:
        data = np.loadtxt(stream)
    if data.shape!=(2205,60) or not np.isfinite(data).all():
        raise ValueError("Invalid vibration matrix")
    cycles = np.repeat(np.arange(len(data)),3)
    windows = data.reshape(-1,20)
    x,y = windows[:,:10],windows[:,15]
    train = cycles<1323
    val = (cycles>1323)&(cycles<1764)
    test = cycles>1764
    threshold = np.quantile(y[train],.90)
    slope = (x @ (np.arange(10)-4.5))/82.5
    preds = dict(persistence=x[:,-1], mean=x.mean(axis=1),
                 trend=x.mean(axis=1)+10.5*slope,
                 ridge=Ridge(alpha=1).fit(x[train],y[train]).predict(x),
                 boosting=HistGradientBoostingRegressor(random_state=7,early_stopping=False)
                 .fit(x[train],y[train]).predict(x))
    scores = {}
    for split,mask in [("validation",val),("holdout",test)]:
        scores[split] = {}
        truth = y[mask]>=threshold
        for model,pred in preds.items():
            error = pred[mask]-y[mask]
            positive = pred[mask]>=threshold
            scores[split][model] = dict(mae=float(np.mean(abs(error))),
                rmse=float(np.sqrt(np.mean(error**2))),
                tp=int(sum(positive&truth)),fp=int(sum(positive&~truth)),
                fn=int(sum(~positive&truth)),tn=int(sum(~positive&~truth)))
    scores.update(archive=SHA,threshold=float(threshold),horizon_s=6)
    (root/"forecast.json").write_text(json.dumps(scores,indent=2))
    np.savetxt(root/"predictions.csv",np.column_stack([cycles, np.arange(len(y))%3,
               y,*preds.values()])[val|test],delimiter=",",comments="",
               header="cycle_zero_based,window,actual,"+",".join(preds))

