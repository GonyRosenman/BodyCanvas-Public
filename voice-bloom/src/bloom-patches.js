const controls={cutoff:4200,color:.20,detune:0,drive:0,chorus:0,upper:.08,modulation:0,glide:.01,resonance:0};
export const BLOOM_PATCHES={
 lead:{timbre:{wave:'mallet',attack:.018,decay:.42,sustain:.18,release:.14,level:.70,color:.22,glide:.01},controls,pan:-.12},
 answer:{timbre:{wave:'fm',attack:.08,decay:.8,sustain:.72,release:.7,level:.30,color:.28,glide:.01},controls:{...controls,cutoff:3600,upper:.16},pan:0}
};
