"""MBart (BARTpho-syllable) with an extra token-level error-detection head.

Two outputs share one encoder:
  * generation head  – standard seq2seq correction (``model.generate``)
  * detection head   – per-token P(error) on the encoder output
                       (``model.detect`` / ``det_logits`` in ``forward``)
"""

from dataclasses import dataclass
from typing import Optional

import torch
import torch.nn as nn
from transformers import MBartConfig, MBartForConditionalGeneration
from transformers.modeling_outputs import Seq2SeqLMOutput


@dataclass
class Seq2SeqLMOutputWithDetection(Seq2SeqLMOutput):
    det_loss: Optional[torch.FloatTensor] = None
    det_logits: Optional[torch.FloatTensor] = None


class MBartMultiTaskForSpellCheck(MBartForConditionalGeneration):
    config_class = MBartConfig

    def __init__(self, config):
        super().__init__(config)
        self.num_error_label = 2
        self.detection_head = nn.Sequential(
            nn.Linear(config.d_model, config.d_model),
            nn.ReLU(),
            nn.Dropout(config.dropout),
            nn.Linear(config.d_model, self.num_error_label),
        )
        self._init_detection_head()

    def _init_detection_head(self):
        for module in self.detection_head.modules():
            if isinstance(module, nn.Linear):
                nn.init.normal_(module.weight, mean=0.0, std=0.02)
                if module.bias is not None:
                    nn.init.zeros_(module.bias)

    def forward(self, input_ids=None, attention_mask=None, labels=None, error_labels=None, **kwargs):
        kwargs.pop("return_dict", None)
        kwargs.pop("output_hidden_states", None)
        kwargs.pop("num_items_in_batch", None)

        outputs = super().forward(
            input_ids=input_ids,
            attention_mask=attention_mask,
            labels=labels,
            return_dict=True,
            **kwargs,
        )

        det_loss, det_logits = None, None
        if input_ids is not None and outputs.encoder_last_hidden_state is not None:
            det_logits = self.detection_head(outputs.encoder_last_hidden_state)
            if error_labels is not None:
                active = attention_mask.view(-1) == 1
                active_logits = det_logits.view(-1, self.num_error_label)[active]
                active_labels = error_labels.view(-1)[active]
                det_loss = nn.CrossEntropyLoss()(active_logits, active_labels)

        return Seq2SeqLMOutputWithDetection(
            loss=outputs.loss,
            logits=outputs.logits,
            past_key_values=outputs.past_key_values,
            decoder_hidden_states=outputs.decoder_hidden_states,
            decoder_attentions=outputs.decoder_attentions,
            cross_attentions=outputs.cross_attentions,
            encoder_last_hidden_state=outputs.encoder_last_hidden_state,
            encoder_hidden_states=outputs.encoder_hidden_states,
            encoder_attentions=outputs.encoder_attentions,
            det_loss=det_loss,
            det_logits=det_logits,
        )

    @torch.no_grad()
    def detect(self, input_ids, attention_mask=None):
        """Per-token error probability, shape (batch, seq_len). Encoder-only, no decoding."""
        if attention_mask is None:
            attention_mask = torch.ones_like(input_ids)
        enc = self.get_encoder()(input_ids=input_ids, attention_mask=attention_mask, return_dict=True)
        logits = self.detection_head(enc.last_hidden_state)
        return torch.softmax(logits.float(), dim=-1)[..., 1]
