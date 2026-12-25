/** Authored combinations, not genre or sung-tempo recognition. All rates use a causal local clock. */
export const LAB_PRESETS=Object.freeze({
 fractal:{labScene:'fractal',label:'Fractal · branching echoes',vocalStyle:'lab-halo',scene:'weave',branching:true,evolution:.8,grainSize:.14,pitchShift:0,pulseDepth:.68,pulseRate:2.2,voiceBlend:.78,color:.3,room:.7,echo:.55,music:.5,vocoder:.06},
 halo:{labScene:'halo',label:'Halo · choral drift',vocalStyle:'lab-halo',scene:'shadow',grainSize:.12,pitchShift:0,pulseDepth:.08,pulseRate:.9,voiceBlend:.75,color:.3,room:.75,echo:.25,music:.32,vocoder:.06},
 pulse:{labScene:'pulse',label:'Pulse · metallic figures',vocalStyle:'lab-pulse',scene:'weave',grainSize:.06,pitchShift:0,pulseDepth:.72,pulseRate:2.4,voiceBlend:.82,color:.35,room:.3,echo:.6,music:.4,vocoder:.12},
 mirage:{labScene:'mirage',label:'Mirage · reverse orbit',vocalStyle:'lab-mirage',scene:'current',grainSize:.10,pitchShift:12,pulseDepth:.35,pulseRate:1.4,voiceBlend:.8,color:.25,room:.65,echo:.45,music:.38,vocoder:.05}
});
export const labPreset=name=>({vocoderVoice:0,voiceMotion:0,spaceSource:0,branching:false,evolution:0,...(LAB_PRESETS[name]??LAB_PRESETS.halo)});
