// Seeded so refreshing the overview never reshuffles the particles.
export function starburst(seed: number) {
  const random = () => {
    seed = (seed * 16807) % 2147483647;
    return seed / 2147483647;
  };
  const count = 30;
  return Array.from({ length: count }, (_, i) => {
    const angle = ((i + random() * 0.8) * 2 * Math.PI) / count;
    const distance = 46 + random() * 43;
    return {
      x: Math.cos(angle) * distance,
      y: Math.sin(angle) * distance,
      radius: 1 + 2 * random() ** 2,
      opacity: 0.21 + random() * 0.14,
      delay: -random() * 5,
    };
  });
}
