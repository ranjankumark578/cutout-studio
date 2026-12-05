#!/usr/bin/env python3
"""
fix_cutout.py  --  reproduces 70837_fixed_v2.png exactly.

Pipeline
  Stage 1  Cutout PNG (with blue circles drawn on it) + original photo
           -> rebuild every circled area from the original photo, remove the circles.
  Stage 2  Phone screenshot of stage-1 result (with new blue circles) + original photo
           -> register screenshot to the photo (SIFT), map the circles to photo pixels,
              remove wall-coloured fringe on hair edges, restore the cut shoulder rim.
Nothing outside the circled areas is changed.

Usage
  pip install numpy opencv-python pillow scipy
  python fix_cutout.py --cutout 70837.png --original 70840_1.jpg \
                       --screenshot 70928.jpg --out 70837_fixed_v2.png
"""
import argparse
import numpy as np, cv2
from PIL import Image
from scipy import ndimage as ndi


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def hull_mask(xs, ys, H, W):
    pts = np.stack([xs, ys], 1).astype(np.int32)
    m = np.zeros((H, W), np.uint8)
    cv2.fillConvexPoly(m, cv2.convexHull(pts), 1)
    return m.astype(bool)


# ----------------------------------------------------------------------------
# Stage 1: rebuild circled areas of the cutout from the original photo
# ----------------------------------------------------------------------------
def stage1(cutout_path, original_path):
    A = np.array(Image.open(cutout_path).convert('RGBA'))
    O = np.array(Image.open(original_path).convert('RGB'))
    H, W = O.shape[:2]
    a = A.astype(np.float32); o = O.astype(np.float32)
    oldA = a[..., 3] / 255.

    # blue annotation pixels baked into the PNG
    blue = (A[..., 2] > 200) & (A[..., 0] < 90) & (A[..., 1] < 130) & (A[..., 3] > 0)
    lab, n = ndi.label(ndi.binary_dilation(blue, iterations=8))
    comps = [i for i in range(1, n + 1) if (lab == i).sum() > 5000]   # real circles only

    regions = []
    for i in comps:
        ys, xs = np.where(lab == i)
        hm = hull_mask(xs, ys, H, W)
        kind = 'shoulder' if xs.min() > 850 and ys.min() > 800 else 'head'
        ann = ndi.binary_dilation(blue & (lab == 0) | (lab == i) & blue, iterations=7) & (lab == i)
        regions.append((kind, hm, ann))

    newA = oldA.copy(); newRGB = a[..., :3].copy()
    solid = ndi.binary_erosion(oldA > 0.99, iterations=5)
    allann = np.zeros((H, W), bool)
    for k, hm, ann in regions: allann |= ann

    for kind, hm, ann in regions:
        hm = ndi.binary_dilation(hm, iterations=2)
        if kind == 'head':
            # local wall colour (robust, normalised convolution), key by colour distance
            wall = (oldA < 0.01) & ~ndi.binary_dilation(allann, iterations=10)
            near = ndi.binary_dilation(hm, iterations=90) & wall
            med = np.median(o[near], axis=0)
            d0 = np.linalg.norm(o - med, axis=-1)
            wall &= (d0 < 35)
            w = wall.astype(np.float32)
            s = 28
            num = np.stack([cv2.GaussianBlur(o[..., c] * w, (0, 0), s) for c in range(3)], -1)
            den = cv2.GaussianBlur(w, (0, 0), s)[..., None] + 1e-6
            bg = num / den
            d = np.linalg.norm(o - bg, axis=-1)
            al = np.clip((d - 28) / (80 - 28), 0, 1)
            al = cv2.GaussianBlur(al, (0, 0), 0.6)
        else:
            sat = o[..., 2] - o[..., 0]                 # shirt is strongly blue; wall/pink/yellow are not
            al = np.clip((sat - 22) / (62 - 22), 0, 1)
            al = cv2.GaussianBlur(al, (0, 0), 0.6)

        ann_d = ann
        use = hm & ~(solid & ~ann_d)                    # keep deep interior untouched
        wgt = cv2.GaussianBlur(hm.astype(np.float32), (0, 0), 3)
        wgt = np.where(ann_d | ndi.binary_erosion(hm, iterations=6), 1.0, wgt)
        wgt = np.where(use, wgt, 0)
        newA = newA * (1 - wgt) + al * wgt

        core = (al > 0.97) & hm
        core |= (solid & ~ann_d)
        idx = ndi.distance_transform_edt(~core, return_distances=False, return_indices=True)
        near_col = o[idx[0], idx[1]]
        f = np.where((al[..., None] > 0.97), o, near_col)
        newRGB = np.where((wgt[..., None] > 0), newRGB * (1 - wgt[..., None]) + f * wgt[..., None], newRGB)

    # cleanup inside the edited regions only
    hullall = np.zeros((H, W), bool)
    for k, hm, ann in regions: hullall |= ndi.binary_dilation(hm, iterations=2)

    M = newA > 0.5
    filled = ndi.binary_fill_holes(M)
    holes = filled & ~M & hullall
    hl, hn = ndi.label(holes)
    for i in range(1, hn + 1):
        comp = hl == i
        if comp.sum() < 4000:
            newA[comp] = 1.0; newRGB[comp] = o[comp]

    fix2 = (hullall & (newA > 0.0) & (newA < 0.97)
            & ndi.binary_erosion(ndi.binary_dilation(newA > 0.97, iterations=4), iterations=4)
            & ~ndi.binary_dilation(newA < 0.02, iterations=2))
    newA[fix2] = 1.0; newRGB[fix2] = o[fix2]

    bgd = ndi.distance_transform_edt(newA > 0.02)
    deep = hullall & (newA < 0.999) & (bgd > 7)         # translucent but deep inside = solid
    newA[deep] = 1.0; newRGB[deep] = o[deep]

    cl, cn = ndi.label(newA > 0.03)
    sizes = ndi.sum(np.ones_like(newA), cl, range(1, cn + 1))
    for i, sz in enumerate(sizes, 1):
        if sz < 300:
            newA[(cl == i) & hullall] = 0

    out = np.dstack([np.clip(newRGB, 0, 255), np.clip(newA, 0, 1) * 255]).astype(np.uint8)
    return out, O


# ----------------------------------------------------------------------------
# Stage 2: circles drawn on a screenshot -> hair fringe + left shoulder rim
# ----------------------------------------------------------------------------
def register_blue(screenshot_path, original_path, H, W):
    o = cv2.imread(original_path); S = cv2.imread(screenshot_path)
    sift = cv2.SIFT_create(4000)
    k1, d1 = sift.detectAndCompute(cv2.cvtColor(o, cv2.COLOR_BGR2GRAY), None)
    k2, d2 = sift.detectAndCompute(cv2.cvtColor(S, cv2.COLOR_BGR2GRAY), None)
    m = cv2.BFMatcher().knnMatch(d2, d1, k=2)
    good = [x for x, y in m if x.distance < 0.7 * y.distance]
    src = np.float32([k2[g.queryIdx].pt for g in good])
    dst = np.float32([k1[g.trainIdx].pt for g in good])
    M, _ = cv2.estimateAffinePartial2D(src, dst, ransacReprojThreshold=3)
    b, g, r = S[..., 0].astype(int), S[..., 1].astype(int), S[..., 2].astype(int)
    bl = ((b > 200) & (r < 90) & (g < 130)).astype(np.uint8) * 255
    return cv2.warpAffine(bl, M, (W, H), flags=cv2.INTER_LINEAR) > 127


def stage2(base_rgba, O, bw):
    H, W = O.shape[:2]
    base = base_rgba.astype(np.float32)
    O = O.astype(np.float32)
    lab, n = ndi.label(ndi.binary_dilation(bw, iterations=10))
    hulls = {}
    for i in range(1, n + 1):
        ys, xs = np.where(lab == i)
        if len(ys) < 800: continue
        m = hull_mask(xs, ys, H, W)
        x0 = xs.min()
        key = 'sh' if x0 < 100 and ys.min() > 700 else ('left' if x0 < 300 else 'tr')
        hulls[key] = ndi.binary_dilation(m, iterations=2)

    A = base[..., 3] / 255.; RGB = base[..., :3].copy()
    newA = A.copy(); newRGB = RGB.copy()
    oL = O @ np.array([0.299, 0.587, 0.114], np.float32)

    # hair edges: remove wall-coloured (white/grey) fringe
    for key in ('tr', 'left'):
        hm = hulls[key]
        bgmask = (A < 0.02)
        dist_bg = ndi.distance_transform_edt(~bgmask)
        band = hm & (dist_bg <= 16) & (A > 0.0)
        skin = (O[..., 0] - O[..., 2]) > 24
        cand = band & ~skin
        Lw = np.median(oL[hm & (A < 0.01) & (oL > 120)]) if (hm & (A < 0.01) & (oL > 120)).any() else 195
        hairL = 50.
        al = np.clip((Lw - oL) / (Lw - hairL), 0, 1)
        al = cv2.GaussianBlur(al.astype(np.float32), (0, 0), 0.5)
        core = (A > 0.97) & (oL < 85) & ~skin
        idx = ndi.distance_transform_edt(~core, return_distances=False, return_indices=True)
        hairc = O[idx[0], idx[1]]
        use = cand & hm
        wgt = cv2.GaussianBlur(hm.astype(np.float32), (0, 0), 3)
        wgt = np.where(ndi.binary_erosion(hm, iterations=6), 1.0, wgt)
        na = np.minimum(A, al)                           # only ever removes wall-coloured bits
        newA = np.where(use, A * (1 - wgt) + na * wgt, newA)
        f = np.where((oL < 85)[..., None] & (al[..., None] > 0.9), O, hairc)
        newRGB = np.where(use[..., None] & (newA[..., None] > 0),
                          RGB * (1 - wgt[..., None]) + f * wgt[..., None], newRGB)

    # left shoulder: restore the cut-off rim using the shirt's blue-ness
    hm = hulls['sh']
    sat = O[..., 2] - O[..., 0]
    al = np.clip((sat - 22) / (62 - 22), 0, 1)
    al = cv2.GaussianBlur(al.astype(np.float32), (0, 0), 0.6)
    solid = ndi.binary_erosion(A > 0.99, iterations=5)
    use = hm & ~solid
    wgt = cv2.GaussianBlur(hm.astype(np.float32), (0, 0), 3)
    wgt = np.where(ndi.binary_erosion(hm, iterations=6), 1.0, wgt)
    wgt = np.where(use, wgt, 0)
    core = (al > 0.97) & hm | solid
    idx = ndi.distance_transform_edt(~core, return_distances=False, return_indices=True)
    nc = O[idx[0], idx[1]]
    f = np.where(al[..., None] > 0.97, O, nc)
    newA = newA * (1 - wgt) + al * wgt
    newRGB = np.where((wgt[..., None] > 0), newRGB * (1 - wgt[..., None]) + f * wgt[..., None], newRGB)

    allh = hulls['sh'] | hulls['tr'] | hulls['left']
    cl, cn = ndi.label(newA > 0.03)
    sz = ndi.sum(np.ones_like(newA), cl, range(1, cn + 1))
    for i, s in enumerate(sz, 1):
        if s < 300: newA[(cl == i) & allh] = 0

    return np.dstack([np.clip(newRGB, 0, 255), np.clip(newA, 0, 1) * 255]).astype(np.uint8)


# ----------------------------------------------------------------------------
if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--cutout', required=True)
    ap.add_argument('--original', required=True)
    ap.add_argument('--screenshot', required=True)
    ap.add_argument('--out', default='70837_fixed_v2.png')
    ap.add_argument('--stage1-out', default=None, help='optionally save the stage-1 result')
    a = ap.parse_args()

    base, O = stage1(a.cutout, a.original)
    if a.stage1_out:
        Image.fromarray(base, 'RGBA').save(a.stage1_out)
    H, W = O.shape[:2]
    bw = register_blue(a.screenshot, a.original, H, W)
    out = stage2(base, O, bw)
    Image.fromarray(out, 'RGBA').save(a.out)
    print('saved', a.out, out.shape)
