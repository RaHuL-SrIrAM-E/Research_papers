import random


def seed_everything(seed: int) -> None:
    """Seed Python's RNG, plus NumPy and PyTorch if installed."""
    random.seed(seed)
    try:
        import numpy
    except ImportError:
        pass
    else:
        numpy.random.seed(seed)
    try:
        import torch
    except ImportError:
        pass
    else:
        torch.manual_seed(seed)
