import { Bloom, EffectComposer, ToneMapping, Vignette } from "@react-three/postprocessing";
import { ToneMappingMode } from "postprocessing";

/**
 * Glow for lit windows, lamps and lanterns in the night themes, and a vignette that
 * draws the eye to the middle. The composer switches the renderer's tone mapping off,
 * so it is applied here last, as without effects (review of the city upgrade).
 */
export default function Effects({ bloom }: { bloom: number }) {
  return (
    <EffectComposer multisampling={4}>
      <Bloom mipmapBlur intensity={bloom} luminanceThreshold={0.6} luminanceSmoothing={0.25} />
      <Vignette offset={0.32} darkness={0.55} />
      <ToneMapping mode={ToneMappingMode.ACES_FILMIC} />
    </EffectComposer>
  );
}
