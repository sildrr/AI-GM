import archer from "./assets/mini-archer.webp";
import dwarf from "./assets/mini-dwarf.webp";
import guard from "./assets/mini-guard.webp";
import knight from "./assets/mini-knight.webp";
import mage from "./assets/mini-mage.webp";
import scout from "./assets/mini-scout.webp";

// Art assignments belong to the isolated encounter, independent of unit ordering.
export const caveMiniatures: Readonly<Record<string,string>> = {
  phone: archer,
  Claude: knight,
  DeepSeek: dwarf,
  sildr: mage,
  循声而来的地精: scout,
  岩台上的地精守卫: guard,
};
