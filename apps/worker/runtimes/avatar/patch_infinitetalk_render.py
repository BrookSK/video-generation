"""Limita a memória usada no carregamento BF16 do checkout fixado do InfiniteTalk."""

import sys
from pathlib import Path

TARGET = "wan/multitalk.py"
REPLACEMENTS = (
    (
        b"from .modules.t5 import T5EncoderModel, T5LayerNorm, T5RelativeEmbedding",
        b"from .modules.t5 import T5EncoderModel, T5LayerNorm, T5RelativeEmbedding\n"
        b"from ._estudioia_render import load_sharded_weights, report_progress",
    ),
    (
        b"                merged_state_dict = {}\n"
        b"                for weight_file in weight_files:\n"
        b"                    sd = load_file(weight_file)\n"
        b"                    merged_state_dict.update(sd)\n"
        b"                self.model.load_state_dict(merged_state_dict)\n",
        b"                load_sharded_weights(self.model, weight_files)\n",
    ),
    (
        b"            lora_wrapper = WanLoraWrapper(self.model)\n",
        b'            report_progress("lora_loading")\n'
        b"            lora_wrapper = WanLoraWrapper(self.model)\n",
    ),
    (
        b"                lora_wrapper.apply_lora(lora_name, lora_scale, "
        b"param_dtype=self.param_dtype, device=self.device)\n",
        b"                lora_wrapper.apply_lora(lora_name, lora_scale, "
        b"param_dtype=self.param_dtype, device=self.device)\n"
        b'            report_progress("lora_loaded")\n',
    ),
    (
        b"            if not os.path.exists(audio_embedding_path):\n"
        b"                continue\n"
        b"            full_audio_emb = torch.load(audio_embedding_path)\n"
        b"            if torch.isnan(full_audio_emb).any():\n"
        b"                continue\n"
        b"            if full_audio_emb.shape[0] <= frame_num:\n"
        b"                continue\n"
        b"            full_audio_embs.append(full_audio_emb) ",
        b"            if not os.path.exists(audio_embedding_path):\n"
        b'                raise FileNotFoundError("InfiniteTalk audio embedding missing")\n'
        b"            full_audio_emb = torch.load(audio_embedding_path)\n"
        b"            if not full_audio_emb.shape[0] or not torch.isfinite(full_audio_emb).all():\n"
        b'                raise ValueError("InfiniteTalk audio embedding invalid")\n'
        b"            if full_audio_emb.shape[0] <= frame_num:\n"
        b"                if HUMAN_NUMBER != 1:\n"
        b'                    raise ValueError("InfiniteTalk multi-speaker audio too short")\n'
        b"                # Existing clamping extends the final embedding through the clip.\n"
        b"                # Render one model window and keep only the frames covering the speech.\n"
        b"                max_frames_num = min(max_frames_num, full_audio_emb.shape[0])\n"
        b"            full_audio_embs.append(full_audio_emb)",
    ),
    (
        b"        # init teacache\n",
        b'        report_progress("inference_started")\n'
        b"        # init teacache\n",
    ),
    (
        b"            if is_first_clip:\n"
        b"                gen_video_list.append(videos)\n",
        b"            if is_first_clip:\n"
        b"                gen_video_list.append(videos)\n"
        b'                report_progress("first_frames_decoded")\n',
    ),
)


def main(checkout: Path) -> None:
    target = checkout / TARGET
    source = target.read_bytes()
    for anchor, replacement in REPLACEMENTS:
        if source.count(anchor) != 1:
            raise ValueError(f"Âncora do InfiniteTalk ausente ou repetida em {TARGET}.")
        source = source.replace(anchor, replacement)
    compile(source, TARGET, "exec")
    helper = Path(__file__).with_name("infinitetalk_render.py")
    (target.parent / "_estudioia_render.py").write_bytes(helper.read_bytes())
    target.write_bytes(source)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
