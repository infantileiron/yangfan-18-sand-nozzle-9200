import warnings

import numpy as np
from scipy.spatial.distance import cdist
from sklearn.cluster import OPTICS


def extract(scaled, xi):
    model = OPTICS(min_samples=6, min_cluster_size=12, max_eps=1.2, xi=xi, n_jobs=1)
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="All reachability values are inf.*", category=UserWarning)
        labels = model.fit_predict(scaled)
    clusters = {int(label): np.flatnonzero(labels == label) for label in np.unique(labels) if label >= 0}
    if not clusters:
        raise ValueError("未提取到至少 12 条的稳定工况。请检查试带密度或调整 xi 后重算。")
    return labels, clusters


def medoid(vectors, members):
    points = vectors[members]
    return int(members[np.argmin(cdist(points, points).sum(axis=1))])
