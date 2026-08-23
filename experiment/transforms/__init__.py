from .baseline import transform_baseline
from .full import transform_full

TRANSFORMS = {
    "baseline": transform_baseline,
    "full": transform_full,
}
