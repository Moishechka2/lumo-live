"""One fixed offline worker. Run with the isolated Apple MLX environment."""
from pathlib import Path
import os
import sys
import json

root=Path.home()/'.local/share/lumo-wan'
base=root/'weights/Wan-AI/Wan2.1-T2V-1.3B'
quant=root/'umt5-4bit'

def local(repo,filename):
    if repo!="Wan-AI/Wan2.1-T2V-1.3B":raise ValueError("Недоступная модель Wan")
    p=(base/filename).resolve()
    if not p.is_relative_to(base) or not p.is_file():raise ValueError("Не хватает локальных весов Wan")
    return str(p)

def main():
    os.environ.update(HF_HUB_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1",TOKENIZERS_PARALLELISM="false",
                      PATH=str(Path.home()/".local/bin")+":/usr/bin:/bin")
    sys.path.insert(0,str(root/'src'))
    import mlx.core as mx
    import mlx.nn as nn
    from wan import pipeline,utils
    from wan.t5 import create_umt5_xxl_encoder
    mx.set_cache_limit(0)
    utils._hf_download=local
    def load(name):
        model=create_umt5_xxl_encoder()
        nn.quantize(model,bits=4,group_size=64,class_predicate=lambda k,m:isinstance(m,nn.Linear) or k=="token_embedding")
        # Materialize one encoder block at a time instead of pinning the full T5.
        def apply(ids,mask=None):
            def restore(module,prefix):
                values={}
                for path in quant.glob(prefix+".*.safetensors"):
                    values.update({k[len(prefix)+1:]:v for k,v in mx.load(str(path)).items()})
                module.load_weights(list(values.items()),strict=True)
            restore(model.token_embedding,"token_embedding")
            x=model.token_embedding(ids)
            mx.eval(x)
            for i,block in enumerate(model.blocks):
                restore(block,"blocks."+str(i))
                x=block(x,mask=mask,pos_bias=None)
                mx.eval(x)
                for param in ("attn","ffn"):
                    setattr(block,param,None)
            restore(model.norm,"norm")
            return model.norm(x)
        return apply
    def encode(ids,mask=None):
        return load("t2v-1.3B")(ids,mask)
    pipeline.load_t5=lambda name:encode
    pipeline.load_dit=lambda *a,**kw:None
    pipeline.load_vae=lambda name:None
    args=json.load(sys.stdin)
    query=args['prompt']
    if not isinstance(query,str) or not 1<=len(query)<=820:raise ValueError("Неверное описание")
    pipe=pipeline.WanPipeline("t2v-1.3B")

    gen=pipe.generate_latents(query,negative_prompt="still frame, text, subtitles, watermark, slideshow",
        size=tuple(args['size']),frame_num=args['frames'],num_steps=args['steps'],guidance=5.,shift=5.,seed=args.get("seed",42),teacache=False,verbose=False)
    mx.eval(next(gen))
    del pipe.t5
    mx.clear_cache()
    pipe.flow=utils.load_dit("t2v-1.3B")
    nn.quantize(pipe.flow,bits=4)
    print("Текст обработан",flush=True)
    for i,x in enumerate(gen):
        mx.eval(x)
        print("Шаг",i+1,flush=True)
    del pipe.flow
    mx.clear_cache()
    pipe.vae=utils.load_vae("t2v-1.3B")
    frames=pipe.decode(x)
    mx.eval(frames)
    if not mx.all(mx.isfinite(frames)).item():raise ValueError("Не удалось декодировать результат")
    if not utils.save_video(frames,"clip.mp4"):raise ValueError("Не удалось сохранить MP4")
    print("Peak GiB",round(mx.get_peak_memory()/2**30,2))

if __name__=="__main__":main()
