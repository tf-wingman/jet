import { useEffect, useRef } from "react";
import {
  palette,
  scenes,
  mill,
  mill_turn,
} from "../../assets/status-scenes.json";

export { scenes };
type Scene = (typeof scenes)[number];

function paint(ctx: CanvasRenderingContext2D, scene: Scene, frame: number) {
  const { width, height } = ctx.canvas;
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
  if (scene.sky === "rainbow") {
    const top = Math.floor((height - scene.trail.length) / 2);
    for (let j = 0; j < scene.trail.length; j++) {
      const edge = Math.min(j, scene.trail.length - j - 1);
      const inset = [3, 1, 1][edge] ?? 0;
      ctx.fillStyle = "#" + palette[scene.trail[j] as keyof typeof palette];
      ctx.fillRect(inset, top + j, width - 2 * inset, 1);
    }
    const size = Math.max(...scene.sprite.map((row) => row.length));
    const x = 1 + Math.floor(((frame % 60) * (width - size - 2)) / 60);
    ctx.save();
    if (frame % 120 >= 60) {
      ctx.translate(width, 0);
      ctx.scale(-1, 1);
    }
    stamp(scene.sprite, x, Math.floor((height - scene.sprite.length) / 2));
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
    schedule();
    reduced.addEventListener("change", schedule);
    document.addEventListener("visibilitychange", schedule);
    return () => {
      window.clearInterval(timer);
      reduced.removeEventListener("change", schedule);
      document.removeEventListener("visibilitychange", schedule);
    };
  }, [scene, motion]);
  return scene ? (
    <canvas
      ref={canvas}
      data-scene={id}
      width={120}
      height={18}
      aria-hidden="true"
    />
  ) : null;
}
