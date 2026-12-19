import { useEffect, useRef } from "react";
import catUrl from "../../assets/nyan-cat.png";
import {
  palette,
  scenes,
  mill,
  mill_turn,
} from "../../assets/status-scenes.json";

export { scenes };
type Scene = (typeof scenes)[number];

const cat = new Image();
cat.src = catUrl;

function paint(ctx: CanvasRenderingContext2D, scene: Scene, frame: number) {
  const width = 120,
    height = 18;
  ctx.setTransform(
    ctx.canvas.width / width,
    0,
    0,
    ctx.canvas.height / height,
    0,
    0,
  );
  ctx.clearRect(0, 0, width, height);
  const pixel = (x: number, y: number, key: string) => {
    ctx.fillStyle = "#" + palette[key as keyof typeof palette];
    ctx.fillRect(x, y, 1, 1);
  };
  const stamp = (sprite: string[], x: number, y: number) => {
    sprite.forEach((row, j) => {
      for (let i = 0; i < row.length; i++)
        if (row[i] !== ".") pixel(x + i, y + j, row[i]);
    });
  };
  const space = scene.sky === "space";
  const step = (delay: number) =>
    [0, 1, 2, 1, 0, -1, -2, -1][(Math.floor(frame / 2) - delay) & 7];
  if (space) {
    ctx.save();
    ctx.beginPath();
    ctx.roundRect(0, 0, width, height, 3);
    ctx.clip();
    ctx.fillStyle = "#" + palette.N;
    ctx.fillRect(0, 0, width, height);
    for (let i = 0; i < 10; i++) {
      const x = ((i * 37 - frame * 2 + 5 * (width - 6)) % (width - 6)) + 3;
      const y = ((i * 11 + 3) % (height - 2)) + 1;
      const phase = i + Math.floor(frame / 2);
      const ink = phase % 3 === 0 ? "w" : "m";
      pixel(x, y, ink);
      if (phase % 7 === 0) {
        for (const d of [-1, 1]) {
          pixel(x + d, y, ink);
          pixel(x, y + d, ink);
        }
      }
    }
    const drift = Math.floor(Math.abs((frame % 80) - 40) / 2);
    const x = 1 + Math.floor(((width - 23) * (90 - drift)) / 100);
    for (let end = x + 7, delay = 0; end > 0; end -= 7, delay++) {
      for (let band = 0; band < scene.trail.length; band++) {
        ctx.fillStyle =
          "#" + palette[scene.trail[band] as keyof typeof palette];
        ctx.fillRect(end - 7, 3 + step(delay) + band * 2, 7, 2);
      }
    }
    if (cat.naturalWidth) ctx.drawImage(cat, x, step(0) - 1.5, 21, 21);
    ctx.restore();
    return;
  }
  if (scene.sky === "rainbow") {
    const top = Math.floor((height - scene.trail.length) / 2);
    for (let j = 0; j < scene.trail.length; j++) {
      const edge = Math.min(j, scene.trail.length - j - 1);
      const inset = [3, 1, 1][edge] ?? 0;
      ctx.fillStyle = "#" + palette[scene.trail[j] as keyof typeof palette];
      ctx.fillRect(inset, top + j, width - 2 * inset, 1);
    }
    const size = 26;
    const x = 1 + Math.floor(((frame % 60) * (width - size - 2)) / 60);
    ctx.save();
    if (frame % 120 >= 60) {
      ctx.translate(width, 0);
      ctx.scale(-1, 1);
    }
    if (cat.naturalWidth)
      ctx.drawImage(cat, x, (height - size) / 2, size, size);
    ctx.restore();
    return;
  }
  const wave = (n: number) => [0, 1, 1, 0, 0, -1, -1, 0][Math.floor(n) & 7];
  const sea = scene.sky === "sea";
  const chase = scene.sky === "mill";
  const limit = width - (chase ? 49 : 39);
  const x =
    limit - Math.floor((Math.abs((frame % 60) - 30) * (limit - 16)) / 30);
  const y = Math.floor((height - scene.sprite.length) / 2) + wave(frame / 2);
  for (let i = 0; i < 6; i++) {
    const dx = (i * 29 - frame * 2 + width * 5) % width;
    const dy = sea
      ? ((138 + 3 * i - Math.floor(frame / 2)) % 14) + 2
      : 2 + ((i * 7) % 14);
    const ink = sea ? "c" : chase ? "n" : "m";
    pixel(dx, dy, ink);
    if ((i + Math.floor(frame / 3)) % 5 === 0) {
      for (const d of [-1, 1]) {
        pixel(dx + d, dy, ink);
        pixel(dx, dy + d, ink);
      }
    }
  }
  const row = chase ? 15 : 9 - Math.floor(scene.trail.length / 2);
  for (let col = 0; col < x + 4; col++) {
    const drift = wave((col - frame * 2) / 5);
    for (let j = 0; j < scene.trail.length; j++) {
      if (sea && (col + frame + j * 4) % 12 < 4) continue;
      pixel(col, row + drift + j, scene.trail[j]);
    }
  }
  stamp(scene.sprite, x, y);
  if (chase) stamp(frame % 8 < 4 ? mill : mill_turn, width - 15, 2);
}

export function StatusArt({ id, motion }: { id: string; motion: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const scene = scenes.find((item) => item.id === id);
  const scale = scene?.sky === "space" || scene?.sky === "rainbow" ? 4 : 1;
  useEffect(() => {
    const context = canvas.current?.getContext("2d");
    if (!context || !scene) return;
    let frame = 20;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
    let timer: number | undefined;
    const schedule = () => {
      window.clearInterval(timer);
      const draw = () => {
        paint(context, scene, frame);
        frame = (frame + 1) % 240;
      };
      draw();
      if (motion && !reduced.matches && !document.hidden)
        timer = window.setInterval(draw, 100);
    };
    if (scale > 1 && !cat.complete) cat.addEventListener("load", schedule);
    schedule();
    reduced.addEventListener("change", schedule);
    document.addEventListener("visibilitychange", schedule);
    return () => {
      cat.removeEventListener("load", schedule);
      window.clearInterval(timer);
      reduced.removeEventListener("change", schedule);
      document.removeEventListener("visibilitychange", schedule);
    };
  }, [scene, motion, scale]);
  return scene ? (
    <canvas
      ref={canvas}
      data-scene={id}
      width={120 * scale}
      height={18 * scale}
      style={scale > 1 ? { imageRendering: "auto" } : undefined}
      aria-hidden="true"
    />
  ) : null;
}
