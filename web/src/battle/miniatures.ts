import archer from "./assets/mini-archer.webp";
import dwarf from "./assets/mini-dwarf.webp";
import guard from "./assets/mini-guard.webp";
import knight from "./assets/mini-knight.webp";
import mage from "./assets/mini-mage.webp";
import scout from "./assets/mini-scout.webp";

export type PartyMember = {id:string; dnd?:{class_id?:string; species?:string}};

export function miniature(unit:{id:string;name:string}, party:PartyMember[]) {
  const member=party.find(c=>c.id===unit.id);
  if(member) {
    if(member.dnd?.species==="dwarf") return dwarf;
    switch(member.dnd?.class_id) {
      case "ranger": case "rogue": return archer;
      case "fighter": case "paladin": case "barbarian": case "cleric": return knight;
      case "wizard": case "sorcerer": case "warlock": case "druid": return mage;
    }
  } else if(/地精|goblin/i.test(unit.name) && !/大地精|熊地精|hobgoblin/i.test(unit.name)) {
    return /守卫|卫兵|近卫|guard/i.test(unit.name) ? guard : scout;
  }
  // Keep the labelled token for creatures without a suitable miniature.
  return undefined;
}
