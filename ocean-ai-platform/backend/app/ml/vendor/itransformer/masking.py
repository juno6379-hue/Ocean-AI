# Vendored from thuml/iTransformer, commit c2426e68ca13f74aaec08045c5c724d8ad328124.
# Ocean-AI adaptation 2026-12-09: preserve selected original classes verbatim;
# package-relative imports and removal of unrelated optional model families only.
# MIT License and exact source digests are retained in LICENSE/provenance.json.
import torch


class TriangularCausalMask():
    def __init__(self, B, L, device="cpu"):
        mask_shape = [B, 1, L, L]
        with torch.no_grad():
            self._mask = torch.triu(torch.ones(mask_shape, dtype=torch.bool), diagonal=1).to(device)

    @property
    def mask(self):
        return self._mask

