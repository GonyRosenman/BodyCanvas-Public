"""Causal past-K/V attention using the installed, unchanged Diffusers processor.

Inspired by extended self-attention in StreamV2V, not a reproduction of its
feature-fusion/merging network. Hooks alter only self-attention K/V sequence
length. The native processor still owns normalization, attention and output.
"""


class PastAttention:
    def __init__(self, model, max_tokens=512):
        import torch
        self.torch=torch;self.max_tokens=max_tokens
        self.banks={};self.pending={};self.handles=[];self.layers=[]
        self.frame=self.epoch=self.time=self.step_index=self.timestep=None
        self.reads=self.writes=0;self.resets=0
        for name,module in model.named_modules():
            if not name.endswith("attn1") or getattr(module,"is_cross_attention",True):continue
            if type(module.processor).__name__!="AttnProcessor2_0" or module.to_k is None or module.to_v is None:
                raise ValueError("Past attention requires the installed ordinary unfused SDPA self-attention processor")
            self.layers.append(name)
            self.handles.append(module.register_forward_pre_hook(self._guard,with_kwargs=True))
            for kind,projection in (("key",module.to_k),("value",module.to_v)):
                def hook(module,args,output,_name=name,_kind=kind):
                    return self._project(_name,_kind,output)
                self.handles.append(projection.register_forward_hook(hook))
        if not self.layers:raise ValueError("No compatible self-attention layers were selected")

    def begin(self,frame,time,epoch):
        if self.epoch!=epoch or self.time is not None and time<self.time:
            self.banks.clear();self.resets+=1
        self.frame,self.time,self.epoch=frame,time,epoch
        self.pending={};self.reads=self.writes=0;self.step_index=None

    def step(self,index,timestep):
        self.step_index,self.timestep=index,float(timestep)

    def _guard(self,module,args,kwargs):
        encoder=kwargs.get("encoder_hidden_states",args[1]if len(args)>1 else None)
        mask=kwargs.get("attention_mask",args[2]if len(args)>2 else None)
        if self.frame is None or self.step_index is None or encoder is not None or mask is not None:
            raise ValueError("Past attention requires an explicit frame/pass and unmasked self-attention")

    def _project(self,name,kind,current):
        torch=self.torch
        if current.ndim!=3 or current.shape[0]!=1:
            raise ValueError("Past attention expects one spatial-token sequence")
        key=(name,self.step_index,kind);prior=self.banks.get(key)
        n=current.shape[1];count=min(n,self.max_tokens)
        indices=torch.linspace(0,n-1,count,device=current.device).long()
        self.pending[key]=(self.frame,self.timestep,current.detach().index_select(1,indices).clone())
        self.writes+=1
        if prior is None:return current
        frame,timestep,cached=prior
        # No mixing denoising noise levels, epochs, current/future frames or shapes.
        if frame>=self.frame or timestep!=self.timestep or cached.shape[-1]!=current.shape[-1]:return current
        self.reads+=1
        return torch.cat((current,cached),dim=1)

    def commit(self):
        if not self.pending:raise RuntimeError("The installed model did not execute the selected attention projections")
        self.banks=self.pending;self.pending={}

    def abort(self):self.pending={}

    def reset(self):
        self.banks.clear();self.pending.clear();self.frame=self.epoch=self.time=self.step_index=self.timestep=None
        self.reads=self.writes=0;self.resets+=1

    def witness(self):
        return {"kind":"causal_past_kv; ordinary_SDXL_image_weights; not_trained_video_model",
            "layers":len(self.layers),"pastTensorReads":self.reads,"currentTensorWrites":self.writes,
            "maximumTokensPerLayerPass":self.max_tokens,"cacheBytes":sum(x[2].numel()*x[2].element_size()for x in self.banks.values()),
            "sourceEpoch":self.epoch,"frame":self.frame,"resets":self.resets,
            "noiseLevelsSeparated":True,"futureFramesUsed":False}

    def close(self):
        for handle in self.handles:handle.remove()
        self.handles=[];self.banks.clear();self.pending.clear()
