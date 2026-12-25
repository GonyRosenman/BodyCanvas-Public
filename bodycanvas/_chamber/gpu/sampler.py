"""Standard Euler-ancestral variance partition, not a new diffusion algorithm.

Reference: https://github.com/crowsonkb/k-diffusion/blob/master/k_diffusion/sampling.py
Eta adjusts sigma_up AND sigma_down. Initial noising and schedule are unchanged.
"""
import json
import math
from pathlib import Path
DECLARATIONS=json.loads((Path(__file__).resolve().parents[1]/'step2/visual/sampler.json').read_text(encoding='utf-8'))
DEFAULTS={k:v['default'] for k,v in DECLARATIONS.items()}
def sampler_values(value=None):
    if value is None:value={}
    if not isinstance(value,dict):raise ValueError('Sampler controls must be an object')
    result=dict(DEFAULTS)
    for k,v in value.items():
        d=DECLARATIONS.get(k)
        if d is None or type(v) not in (int,float) or not math.isfinite(v) or not d['minimum']<=v<=d['maximum']:raise ValueError('Invalid sampler control: '+k)
        result[k]=v
    return result

def ancestral_step(sigma,sigma_next,eta=1.0):
    """Return (down,up), with up²+down²=next_sigma² for descending sigmas.

    The eta1 arithmetic/dtype order is exactly the previous kernel's expression.
    A held seed already makes eta1 conditionally repeatable. Eta is not an
    animation-speed control and is ineffective on a single pass ending at zero.
    """
    eta=sampler_values({'ancestral_eta':eta})['ancestral_eta']
    if isinstance(sigma,bool) or isinstance(sigma_next,bool) or not math.isfinite(float(sigma)) or not math.isfinite(float(sigma_next)) or not 0<=float(sigma_next)<=float(sigma) or float(sigma)<=0:raise ValueError('Ancestral step needs positive descending finite sigmas')
    if eta==0:return sigma_next,sigma_next*0
    up=(sigma_next**2*(sigma**2-sigma_next**2)/sigma**2)**0.5
    if eta!=1:up=up*eta
    down=(sigma_next**2-up**2)**0.5
    return down,up
