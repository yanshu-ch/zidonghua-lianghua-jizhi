# -*- coding: utf-8 -*-
"""量化数学模型：风险平价、最小方差、凯利仓位、逻辑回归概率打分。

只依赖 numpy / pandas / 本地 SQLite，不依赖机器学习第三方包。
用途是作为现有 MA 趋势策略的对照和仓位辅助，不改变五年跟踪账户。
"""
import datetime
import json
import math
import os
import time

import numpy as np
import pandas as pd

import 历史库 as H

try:
    from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
    _HAS_SKLEARN = True
except ImportError:  # pragma: no cover
    GradientBoostingClassifier = None
    RandomForestClassifier = None
    _HAS_SKLEARN = False


BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(BASE, "配置.json")
_CACHE = {"ts": 0.0, "data": None}
CACHE_SECONDS = 600


def load_config():
    with open(CONFIG, encoding="utf-8") as f:
        return json.load(f)


def load_panel():
    """构建全池面板特征与未来 5 日标签，去掉无法计算的样本。"""
    cfg = load_config()
    syms = [it["代码"] for it in cfg["股票池"]]
    k = H.query_kline(symbols=syms)
    if k.empty:
        raise RuntimeError("没有历史行情，先更新数据")
    k = k[["symbol", "date", "open", "high", "low", "close", "volume"]].copy()
    k["date"] = pd.to_datetime(k["date"])
    k = k.sort_values(["symbol", "date"])
    frames = []
    for sym, g in k.groupby("symbol"):
        df = g.sort_values("date").reset_index(drop=True)
        close = df["close"].astype(float)
        vol = df["volume"].astype(float).replace(0, np.nan)
        df["ret_1"] = close.pct_change()
        df["ret_5"] = close.pct_change(5)
        df["ret_10"] = close.pct_change(10)
        df["ret_20"] = close.pct_change(20)
        df["ret_60"] = close.pct_change(60)
        ma20 = close.rolling(20).mean()
        ma60 = close.rolling(60).mean()
        df["ma_gap_20"] = close / ma20 - 1
        df["ma_gap_60"] = close / ma60 - 1
        df["ma_slope"] = ma20.diff(5) / ma20
        df["vol_20"] = df["ret_1"].rolling(20).std()
        df["vol_60"] = df["ret_1"].rolling(60).std()
        df["vol_ratio"] = vol / vol.rolling(20).mean()
        df["volume_z"] = (vol - vol.rolling(20).mean()) / vol.rolling(20).std()
        df["hl_range"] = (df["high"] - df["low"]) / close
        df["dist_high20"] = close / close.rolling(20).max() - 1
        df["dist_low20"] = close / close.rolling(20).min() - 1
        df["fwd_5"] = close.shift(-5) / close - 1
        frames.append(df)
    panel = pd.concat(frames, ignore_index=True)
    feature_cols = [
        "ret_1", "ret_5", "ret_10", "ret_20", "ret_60",
        "ma_gap_20", "ma_gap_60", "ma_slope", "vol_20", "vol_60",
        "vol_ratio", "volume_z", "hl_range", "dist_high20", "dist_low20",
    ]
    panel["label"] = (panel["fwd_5"] > 0).astype(int)
    panel = panel.replace([np.inf, -np.inf], np.nan).dropna(
        subset=feature_cols + ["fwd_5"]
    )
    return panel, feature_cols


def returns_matrix():
    panel, _ = load_panel()
    piv = panel.pivot_table(
        index="date", columns="symbol", values="close"
    ).sort_index().ffill()
    return piv.pct_change().dropna(how="all")


def risk_parity_weights(returns=None):
    """逆波动率起步，迭代到各资产风险贡献接近相等。"""
    returns = returns_matrix() if returns is None else returns
    returns = returns.dropna(axis=1, how="all").fillna(0.0)
    cov = returns.cov().values
    n = cov.shape[0]
    inv_vol = 1.0 / np.sqrt(np.diag(cov) + 1e-12)
    w = inv_vol / inv_vol.sum()
    for _ in range(60):
        port_var = w @ cov @ w
        port_vol = math.sqrt(max(port_var, 1e-12))
        marginal = cov @ w / port_vol
        rc = w * marginal / port_vol
        target = np.ones(n) / n
        w = w * np.sqrt(target / (rc + 1e-12))
        w = np.clip(w, 0.0, 1.0)
        w = w / w.sum()
    return dict(zip(returns.columns, np.round(w, 4)))


def min_variance_weights(returns=None):
    """等收益约束下的解析最小方差组合。"""
    returns = returns_matrix() if returns is None else returns
    returns = returns.dropna(axis=1, how="all").fillna(0.0)
    cov = returns.cov().values
    inv = np.linalg.pinv(cov)
    ones = np.ones(cov.shape[0])
    w = inv @ ones
    w = w / (ones @ w)
    w = np.clip(w, 0.0, 1.0)
    w = w / w.sum()
    return dict(zip(returns.columns, np.round(w, 4)))


def kelly_fraction(win_rate, avg_win, avg_loss, safety=0.25):
    """凯利公式，保守处理：除以 4 并限制最大仓位。"""
    if not (0 < win_rate < 1) or avg_loss <= 0 or avg_win <= 0:
        return 0.0
    b = avg_win / avg_loss
    f = (win_rate * b - (1 - win_rate)) / b
    return round(min(max(f * safety, 0.0), 0.25), 4)


def _sigmoid(z):
    z = np.clip(z, -30, 30)
    return 1.0 / (1.0 + np.exp(-z))


def logistic_fit(X, y, iterations=120, lr=0.08, l2=1e-4):
    m = X.shape[0]
    Xb = np.column_stack([np.ones(m), X])
    w = np.zeros(Xb.shape[1])
    for _ in range(iterations):
        p = _sigmoid(Xb @ w)
        grad = Xb.T @ (p - y) / m + l2 * w
        w = w - lr * grad
    return w


def logistic_prob(X, w):
    return _sigmoid(np.column_stack([np.ones(X.shape[0]), X]) @ w)


def _auc(y_true, prob):
    order = np.argsort(prob)
    y = y_true[order]
    ranks = np.arange(1, len(y) + 1)
    pos = y == 1
    n_pos = pos.sum()
    n_neg = (~pos).sum()
    if n_pos == 0 or n_neg == 0:
        return 0.5
    return float((ranks[pos].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg))


def walk_forward_logistic(panel, feature_cols, train_ratio=0.7):
    panel = panel.sort_values("date").reset_index(drop=True)
    X = panel[feature_cols].values
    y = panel["label"].values
    cut = int(len(y) * train_ratio)
    w = logistic_fit(X[:cut], y[:cut])
    probs = logistic_prob(X[cut:], w)
    valid = np.isfinite(probs)
    if valid.sum() < 2 or cut < 2:
        return {"accuracy": None, "auc": None, "n": 0}
    pred = (probs[valid] >= 0.5).astype(int)
    y_test = y[cut:][valid]
    accuracy = float((pred == y_test).mean())
    auc = _auc(y_test, probs[valid])
    return {"accuracy": round(accuracy, 4), "auc": round(auc, 4),
            "n": int(valid.sum())}


def walk_forward_tree(panel, feature_cols, make_model, train_ratio=0.7):
    """随机森林/梯度提升的样本外验证，前段训练、后段测试。"""
    if not _HAS_SKLEARN:
        return {"accuracy": None, "auc": None, "n": 0}
    panel = panel.sort_values("date").reset_index(drop=True)
    X = panel[feature_cols].values
    y = panel["label"].values
    cut = int(len(y) * train_ratio)
    model = make_model()
    model.fit(X[:cut], y[:cut])
    probs = model.predict_proba(X[cut:])[:, 1]
    valid = np.isfinite(probs)
    if valid.sum() < 2 or cut < 2:
        return {"accuracy": None, "auc": None, "n": 0}
    pred = (probs[valid] >= 0.5).astype(int)
    y_test = y[cut:][valid]
    accuracy = float((pred == y_test).mean())
    auc = _auc(y_test, probs[valid])
    return {"accuracy": round(accuracy, 4), "auc": round(auc, 4),
            "n": int(valid.sum())}


def latest_model_probs(panel, feature_cols, make_model):
    """用全部历史训练一次，预测当前每个标的的概率。"""
    panel = panel.sort_values("date").reset_index(drop=True)
    X = panel[feature_cols].values
    y = panel["label"].values
    model = make_model()
    model.fit(X, y)
    latest_date = panel["date"].max()
    latest = panel[panel["date"] == latest_date]
    prob = model.predict_proba(latest[feature_cols].values)[:, 1]
    return {row["symbol"]: float(p)
            for (_, row), p in zip(latest.iterrows(), prob)}


def model_summary():
    if time.time() - _CACHE["ts"] < CACHE_SECONDS and _CACHE["data"]:
        return _CACHE["data"]
    panel, feature_cols = load_panel()
    ret = returns_matrix()

    logit_metrics = walk_forward_logistic(panel, feature_cols)
    rf_factory = lambda: RandomForestClassifier(
        n_estimators=120, max_depth=5, min_samples_leaf=10,
        random_state=42, n_jobs=-1)
    gb_factory = lambda: GradientBoostingClassifier(
        n_estimators=120, max_depth=3, learning_rate=0.05,
        min_samples_leaf=20, random_state=42)
    rf_metrics = walk_forward_tree(panel, feature_cols, rf_factory)
    gb_metrics = walk_forward_tree(panel, feature_cols, gb_factory)

    latest_date = panel["date"].max()
    latest = panel[panel["date"] == latest_date]
    X_all = panel[feature_cols].values
    y_all = panel["label"].values
    w = logistic_fit(X_all, y_all)
    logit_probs = {
        row["symbol"]: float(p)
        for (_, row), p in zip(
            latest.iterrows(), logistic_prob(latest[feature_cols].values, w))
    }
    rf_probs = latest_model_probs(panel, feature_cols, rf_factory) if _HAS_SKLEARN else {}
    gb_probs = latest_model_probs(panel, feature_cols, gb_factory) if _HAS_SKLEARN else {}

    rows = []
    for symbol in latest["symbol"]:
        lp = logit_probs.get(symbol, 0.5)
        rp = rf_probs.get(symbol, lp)
        gp = gb_probs.get(symbol, lp)
        ensemble = 0.5 * lp + 0.25 * rp + 0.25 * gp
        rows.append({
            "symbol": symbol,
            "logistic": round(lp, 4),
            "random_forest": round(rp, 4),
            "gradient_boosting": round(gp, 4),
            "ensemble": round(ensemble, 4),
            "score": round(ensemble * 100, 1),
        })
    rows.sort(key=lambda item: -item["ensemble"])

    recent = panel.sort_values("date").tail(252 * 2)["fwd_5"]
    gains = recent[recent > 0]
    losses = recent[recent < 0]
    win_rate = len(gains) / max(1, len(recent))
    avg_win = float(gains.mean()) if len(gains) else 0.0
    avg_loss = float(-losses.mean()) if len(losses) else 0.0

    result = {
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "symbols": list(ret.columns),
        "feature_count": len(feature_cols),
        "risk_parity": risk_parity_weights(ret),
        "min_variance": min_variance_weights(ret),
        "kelly": {
            "win_rate": round(win_rate, 4),
            "avg_win": round(avg_win, 6),
            "avg_loss": round(avg_loss, 6),
            "position_fraction": kelly_fraction(win_rate, avg_win, avg_loss),
        },
        "models": {
            "logistic": logit_metrics,
            "random_forest": rf_metrics,
            "gradient_boosting": gb_metrics,
        },
        "latest_probabilities": rows,
    }
    _CACHE["ts"] = time.time()
    _CACHE["data"] = result
    return result


def main():
    print(json.dumps(model_summary(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
