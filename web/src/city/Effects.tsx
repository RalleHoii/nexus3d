import { Bloom, EffectComposer, Vignette } from "@react-three/postprocessing";

/** Glow for lit windows, lamps and lanterns in the night themes, and a soft vignette
 * that draws the eye to the middle. Only with full effects. */
export default function Effects({ bloom, light }: { bloom: number; light: boolean }) {
  const vignette = <Vignette key="vignette" offset={0.32} darkness={light ? 0.22 : 0.55} />;
  return (
    <EffectComposer multisampling={4}>
      {bloom > 0
        ? [<Bloom key="bloom" mipmapBlur intensity={bloom} luminanceThreshold={0.6} luminanceSmoothing={0.25} />, vignette]
        : [vignette]}
    </EffectComposer>
  );
}
