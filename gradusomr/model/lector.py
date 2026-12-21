"""Lector: a staff window image -> the tokens of what it prints.

    image (1 x H x W, a staff space = 12 px; H = cfg.height, 192 to v2, 224 from v3)
      -> CNN (residual, stride 32 vertically, 8 horizontally): H/32 x W/8 cells, 256 ch
      -> + 2-D positions, 2 transformer encoder layers over the cells
      -> decoder: 6 transformer layers, cross-attending the cells, autoregressive
      -> tokens (vocab.py)
    aux: CTC head on the columns (rows attention-pooled), predicting one
         symbol per printed event (notes' positions, rests, barlines, signs)

The CTC head is a training aid -- it ties the encoder's columns to the
left-to-right order of events so the attention decoder neither skips nor
repeats a bar -- and a cheap second opinion at inference (bar counts).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import torch
import torch.nn.functional as F
from torch import Tensor, nn


@dataclass
class LectorConfig:
    vocab_size: int
    d_model: int = 384
    heads: int = 6
    enc_layers: int = 2
    dec_layers: int = 6
    ff: int = 1536
    dropout: float = 0.1
    max_len: int = 512
    cnn: tuple[int, ...] = (64, 128, 192, 256, 256)
    height: int = 192            # the window it reads (v1, v2: 192; from v3: 224, see data/dataset.py)


class ResBlock(nn.Module):
    def __init__(self, cin: int, cout: int, stride: tuple[int, int] = (1, 1)):
        super().__init__()
        self.c1 = nn.Conv2d(cin, cout, 3, stride, 1, bias=False)
        self.b1 = nn.BatchNorm2d(cout)
        self.c2 = nn.Conv2d(cout, cout, 3, 1, 1, bias=False)
        self.b2 = nn.BatchNorm2d(cout)
        self.skip = None
        if stride != (1, 1) or cin != cout:
            self.skip = nn.Sequential(nn.Conv2d(cin, cout, 1, stride, bias=False), nn.BatchNorm2d(cout))

    def forward(self, x: Tensor) -> Tensor:
        y = F.relu(self.b1(self.c1(x)), inplace=True)
        y = self.b2(self.c2(y))
        return F.relu(y + (x if self.skip is None else self.skip(x)), inplace=True)


class Encoder(nn.Module):
    """H x W -> H/32 x W/8 (192 -> 6 rows, 224 -> 7)."""

    def __init__(self, ch: tuple[int, ...]):
        super().__init__()
        c0, c1, c2, c3, c4 = ch
        self.stem = nn.Sequential(nn.Conv2d(1, 32, 3, 1, 1, bias=False), nn.BatchNorm2d(32), nn.ReLU(inplace=True),
                                  nn.Conv2d(32, c0, 3, 2, 1, bias=False), nn.BatchNorm2d(c0), nn.ReLU(inplace=True))
        self.s1 = nn.Sequential(ResBlock(c0, c0), ResBlock(c0, c1, (2, 2)))       # 48 x W/4
        self.s2 = nn.Sequential(ResBlock(c1, c1), ResBlock(c1, c2, (2, 2)))       # 24 x W/8
        self.s3 = nn.Sequential(ResBlock(c2, c2), ResBlock(c2, c3, (2, 1)), ResBlock(c3, c3))  # 12
        self.s4 = nn.Sequential(ResBlock(c3, c4, (2, 1)), ResBlock(c4, c4))       # 6
        self.out_ch = c4

    def forward(self, x: Tensor) -> Tensor:
        return self.s4(self.s3(self.s2(self.s1(self.stem(x)))))


def sinusoid(n: int, d: int, device: torch.device) -> Tensor:
    pos = torch.arange(n, device=device, dtype=torch.float32)[:, None]
    i = torch.arange(0, d, 2, device=device, dtype=torch.float32)[None, :]
    ang = pos / torch.pow(10000.0, i / d)
    pe = torch.zeros(n, d, device=device)
    pe[:, 0::2] = torch.sin(ang)
    pe[:, 1::2] = torch.cos(ang)
    return pe


class Lector(nn.Module):
    def __init__(self, cfg: LectorConfig, ctc_vocab: int):
        super().__init__()
        self.cfg = cfg
        d = cfg.d_model
        self.cnn = Encoder(cfg.cnn)
        self.proj = nn.Linear(self.cnn.out_ch, d)
        self.row_emb = nn.Parameter(torch.zeros(8, d))
        enc_layer = nn.TransformerEncoderLayer(d, cfg.heads, cfg.ff, cfg.dropout, batch_first=True, norm_first=True)
        self.enc = nn.TransformerEncoder(enc_layer, cfg.enc_layers, enable_nested_tensor=False)
        self.enc_norm = nn.LayerNorm(d)
        self.tok = nn.Embedding(cfg.vocab_size, d)
        dec_layer = nn.TransformerDecoderLayer(d, cfg.heads, cfg.ff, cfg.dropout, batch_first=True, norm_first=True)
        self.dec = nn.TransformerDecoder(dec_layer, cfg.dec_layers)
        self.dec_norm = nn.LayerNorm(d)
        self.out = nn.Linear(d, cfg.vocab_size, bias=False)
        self.out.weight = self.tok.weight
        self.ctc_pool = nn.Linear(d, 1)
        self.ctc_head = nn.Linear(d, ctc_vocab + 1)          # last = blank
        self.ctc_blank = ctc_vocab
        nn.init.normal_(self.tok.weight, std=d ** -0.5)

    # -- encoder
    def encode(self, images: Tensor, widths: Tensor) -> tuple[Tensor, Tensor, Tensor, Tensor]:
        """-> memory (B, R*C, d), its padding mask, column features (B, C, d), column mask."""
        f = self.cnn(images)                                  # B, ch, R, C
        B, _, R, C = f.shape
        f = self.proj(f.permute(0, 2, 3, 1))                  # B, R, C, d
        f = f + self.row_emb[:R][None, :, None, :] + sinusoid(C, self.cfg.d_model, f.device)[None, None]
        cols = torch.div(widths + 7, 8, rounding_mode="floor").clamp(max=C)
        col_mask = torch.arange(C, device=f.device)[None, :] >= cols[:, None]          # True = pad
        mask = col_mask[:, None, :].expand(B, R, C).reshape(B, R * C)
        mem = self.enc(f.reshape(B, R * C, -1), src_key_padding_mask=mask)
        mem = self.enc_norm(mem)
        grid = mem.reshape(B, R, C, -1)
        w = torch.softmax(self.ctc_pool(grid).squeeze(-1), dim=1)                    # over rows
        colf = (grid * w[..., None]).sum(1)                                          # B, C, d
        return mem, mask, colf, col_mask

    def ctc_logits(self, colf: Tensor) -> Tensor:
        return self.ctc_head(colf)

    # -- decoder
    def decode(self, tokens: Tensor, mem: Tensor, mem_mask: Tensor) -> Tensor:
        T = tokens.shape[1]
        x = self.tok(tokens) * math.sqrt(self.cfg.d_model) + sinusoid(T, self.cfg.d_model, tokens.device)[None]
        causal = torch.triu(torch.full((T, T), float("-inf"), device=tokens.device), 1)
        y = self.dec(x, mem, tgt_mask=causal, memory_key_padding_mask=mem_mask, tgt_is_causal=True)
        return self.out(self.dec_norm(y))

    def forward(self, images: Tensor, widths: Tensor, tokens: Tensor) -> tuple[Tensor, Tensor, Tensor]:
        mem, mask, colf, col_mask = self.encode(images, widths)
        logits = self.decode(tokens[:, :-1], mem, mask)
        return logits, self.ctc_logits(colf), col_mask

    @torch.no_grad()
    def places(self, images: Tensor, widths: Tensor, tokens: Tensor) -> tuple[Tensor, Tensor]:
        """Where on the page the decoder looks as it writes each of `tokens`
        (B, T; the first a bos): per attention head (all layers' in a row) the
        column it looks at most, and the share of its look that falls there and
        two columns either side -> two (B, heads, T - 1)."""
        mem, mask, colf, _ = self.encode(images, widths)
        B, T, d, H, C = *tokens[:, :-1].shape, self.cfg.d_model, self.cfg.heads, colf.shape[1]
        cols = torch.arange(C, device=mem.device, dtype=torch.float32)
        x = self.tok(tokens[:, :-1]) * math.sqrt(d) + sinusoid(T, d, mem.device)[None]

        def proj(mha: nn.MultiheadAttention, x: Tensor, k: int) -> Tensor:
            y = F.linear(x, mha.in_proj_weight[k * d:(k + 1) * d], mha.in_proj_bias[k * d:(k + 1) * d])
            return y.view(B, y.shape[1], H, d // H).transpose(1, 2)

        at, share = [], []
        for L in self.dec.layers:
            h = L.norm1(x)
            a = F.scaled_dot_product_attention(*(proj(L.self_attn, h, k) for k in range(3)), is_causal=True)
            x = x + L.self_attn.out_proj(a.transpose(1, 2).reshape(B, T, d))
            q, k, v = proj(L.multihead_attn, L.norm2(x), 0), *(proj(L.multihead_attn, mem, k) for k in (1, 2))
            w = (q @ k.transpose(-1, -2) / math.sqrt(d // H)).float()
            w = w.masked_fill(mask[:, None, None, :], float("-inf")).softmax(-1)
            x = x + L.multihead_attn.out_proj((w.to(v.dtype) @ v).transpose(1, 2).reshape(B, T, d))
            x = x + L.linear2(L.activation(L.linear1(L.norm3(x))))
            c = w.view(B, H, T, -1, C).sum(3)                                 # over the rows of the page
            near = c * ((cols - c.argmax(-1, keepdim=True)).abs() <= 2)
            share.append(near.sum(-1))
            at.append((near * cols).sum(-1) / share[-1])
        return torch.cat(at, 1), torch.cat(share, 1)

    @torch.no_grad()
    def greedy_slow(self, images: Tensor, widths: Tensor, bos: int, eos: int, max_len: int = 480) -> Tensor:
        """Reference greedy decoding: re-runs the whole prefix every step."""
        mem, mask, _, _ = self.encode(images, widths)
        B = images.shape[0]
        out = torch.full((B, 1), bos, dtype=torch.long, device=images.device)
        done = torch.zeros(B, dtype=torch.bool, device=images.device)
        for _ in range(max_len):
            logits = self.decode(out, mem, mask)[:, -1]
            nxt = logits.argmax(-1)
            nxt = torch.where(done, torch.full_like(nxt, eos), nxt)
            out = torch.cat([out, nxt[:, None]], 1)
            done |= nxt == eos
            if bool(done.all()):
                break
        return out

    @torch.no_grad()
    def greedy(self, images: Tensor, widths: Tensor, bos: int, eos: int, max_len: int = 480,
               bars: Tensor | None = None, bar_ids: Tensor | None = None) -> Tensor:
        """Batched greedy decoding with cached keys/values (self- and cross-attention):
        each step runs one token through the decoder. Same result as `greedy_slow`.

        With `bars` (B,) and `bar_ids` (the closing-barline token ids), each row is
        held to exactly that many barlines: no end before the last one, the end
        right after it -- the layout already knows how many bars a window holds."""
        mem, mask, _, _ = self.encode(images, widths)
        count = None if bars is None else torch.zeros_like(bars)
        B, d, H = images.shape[0], self.cfg.d_model, self.cfg.heads
        dev = images.device
        attend = (~mask)[:, None, None, :]                                   # True = attend

        def heads(x: Tensor) -> Tensor:
            return x.view(x.shape[0], x.shape[1], H, d // H).transpose(1, 2)

        def proj(mha: nn.MultiheadAttention, x: Tensor, k: int) -> Tensor:
            return F.linear(x, mha.in_proj_weight[k * d:(k + 1) * d], mha.in_proj_bias[k * d:(k + 1) * d])

        layers = list(self.dec.layers)
        mem_kv = [(heads(proj(L.multihead_attn, mem, 1)), heads(proj(L.multihead_attn, mem, 2))) for L in layers]
        cache: list[tuple[list[Tensor], list[Tensor]]] = [([], []) for _ in layers]
        pe = sinusoid(max_len + 1, d, dev)
        out = torch.full((B, 1), bos, dtype=torch.long, device=dev)
        done = torch.zeros(B, dtype=torch.bool, device=dev)
        for t in range(max_len):
            x = self.tok(out[:, -1:]) * math.sqrt(d) + pe[t][None, None]
            for L, (mk, mv), (ks, vs) in zip(layers, mem_kv, cache):
                h = L.norm1(x)
                ks.append(heads(proj(L.self_attn, h, 1)))
                vs.append(heads(proj(L.self_attn, h, 2)))
                a = F.scaled_dot_product_attention(heads(proj(L.self_attn, h, 0)), torch.cat(ks, 2), torch.cat(vs, 2))
                x = x + L.self_attn.out_proj(a.transpose(1, 2).reshape(B, 1, d))
                h = L.norm2(x)
                a = F.scaled_dot_product_attention(heads(proj(L.multihead_attn, h, 0)), mk, mv, attn_mask=attend)
                x = x + L.multihead_attn.out_proj(a.transpose(1, 2).reshape(B, 1, d))
                x = x + L.linear2(L.activation(L.linear1(L.norm3(x))))
            logits = self.out(self.dec_norm(x))[:, -1].float()
            if count is not None:
                full = count >= bars
                logits[:, eos] = torch.where(full, logits[:, eos], torch.full_like(logits[:, eos], float("-inf")))
                logits = torch.where(full[:, None], torch.full_like(logits, float("-inf")), logits)
                logits[:, eos] = torch.where(full, torch.zeros_like(logits[:, eos]), logits[:, eos])
            nxt = logits.argmax(-1)
            nxt = torch.where(done, torch.full_like(nxt, eos), nxt)
            if count is not None:
                count += torch.isin(nxt, bar_ids).long()
            out = torch.cat([out, nxt[:, None]], 1)
            done |= nxt == eos
            if bool(done.all()):
                break
        return out
