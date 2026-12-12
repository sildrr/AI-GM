import {expect,test} from "vitest";
import {miniature,type PartyMember} from "../src/battle/miniatures";
const unit={id:"hero",name:"小狼"};
test("every player style and companion has its own twelve class pieces",()=>{
  const urls=new Set<string>();
  for(const family of ["female","male","claude","deepseek","gemini","gpt"]) {
    for(const role of "barbarian fighter paladin ranger druid monk wizard sorcerer warlock cleric bard rogue".split(" ")) {
      const member:PartyMember={id:"hero",dnd:{class_id:role}};
      if(family==="female" || family==="male") member.portrait_style=family;
      else Object.assign(member,{mode:"ai",companion_id:family});
      const url=miniature(unit,[member]);
      expect(url).toContain(family+"-"+role+".webp");
      urls.add(url!);
    }
  }
  expect(urls.size).toBe(72);
});

test("changing control or form immediately changes the board piece",()=>{
  const party:PartyMember[]=[{id:"hero",dnd:{class_id:"druid"},mode:"ai",companion_id:"claude",portrait_style:"female"}];
  expect(miniature(unit,party)).toContain("claude-druid");
  expect(miniature({...unit,miniature_form:"wolf"},party)).toContain("/wolf.webp");
  party[0].mode="human";
  expect(miniature({...unit,companion_id:"claude"},party)).toContain("female-druid");
});

test("specific monsters take precedence over occupations and unknown creatures stay labelled",()=>{
  for(const [name,key] of [["熊地精守卫","bugbear"],["大地精弓箭手","hobgoblin"],["巨型蜘蛛","spider"],
    ["骷髅弓手","skeleton"],["猫头鹰","owl"],["枭熊","owlbear"],["地精守卫","mini-guard"],["哥布林斥候","mini-scout"],
    ["Hobgoblin","hobgoblin"],["弓手甲","archer"],["弓手乙","archer"],["僵尸","zombie"],["火元素","fire"]]) {
    expect(miniature({id:"foe",name},[])).toContain("/"+key+".webp");
  }
  expect(miniature({id:"foe",name:"未知的剪影"},[])).toBeUndefined();
});
