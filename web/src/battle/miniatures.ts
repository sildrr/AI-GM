import guard from "./assets/mini-guard.webp";
import scout from "./assets/mini-scout.webp";

export type PartyMember = {
  id:string; dnd?:{class_id?:string;species?:string}; portrait_style?:"male"|"female";
  mode?:"ai"|"human"; companion_id?:string; theaterSprite?:string;
};
type Unit = {id:string;name:string;miniature_form?:string;human?:boolean;companion_id?:string};

const sprites=import.meta.glob<string>("./assets/pieces/*.webp",{eager:true,query:"?url",import:"default"});
function sprite(key:string):string|undefined {
  return sprites[`./assets/pieces/${key}.webp`];
}

// Prefer a specific species over occupational suffixes such as "弓手" or "卫兵".
const names:[RegExp,string][]=[
  [/床龙|床铺龙|床褥龙|床.*化.*龙|bed.?dragon|bed wyrmling/i,"bed-dragon"],
  [/肉团|肉块怪|畸变肉|变形失控|异形肉|gibbering mouther/i,"chaos-blob"],
  [/白羊|绵羊|公羊|羊形态|\bsheep\b/i,"sheep"],
  [/古兹|格兹|古斯|\bguz\b/i,"guz"],[/诺克|\bnoke\b/i,"noke"],
  [/猿猴|猿卫|猿.*守卫|猩猩|\bape\b/i,"ape-guard"],
  [/豺狼人|gnoll/i,"gnoll"],[/座狼|恐狼|worg|dire wolf/i,"worg"],
  [/石像鬼|gargoyle/i,"stone-gargoyle"],[/翼魔|winged demon/i,"gargoyle"],
  [/黄蜂|胡蜂|wasp/i,"wasp"],[/蜈蚣|centipede/i,"centipede"],
  [/眼魔|beholder/i,"beholderkin"],[/史拉蟾|slaad/i,"slaad"],[/夺心魔|mind flayer/i,"mind-flayer"],
  [/巫妖|\blich\b/i,"lich"],[/战马|驮马|马匹|^马$|\b(?:war)?horse\b/i,"horse"],
  [/熊地精|\bbugbear/i,"bugbear"],[/大地精|\bhobgoblin/i,"hobgoblin"],
  [/狗头人|\bkobold/i,"kobold"],[/兽人|\borcs?\b/i,"orc"],[/矮人|\bdwar(?:f|ves)/i,"dwarf"],
  [/枭熊|鸮熊|owlbear/i,"owlbear"],[/猫头鹰|鸮|\bowl/i,"owl"],
  [/拟形怪|宝箱怪|\bmimic/i,"mimic"],[/树人|treant/i,"treant"],
  [/巨魔|\btroll/i,"troll"],[/巨人|\bgiants?\b(?!\s+\w)/i,"giant"],
  [/骷髅|白骨兵|skeleton/i,"skeleton"],[/僵尸|丧尸|腐尸|zombie/i,"zombie"],
  [/食尸鬼|ghoul/i,"ghoul"],[/吸血鬼|vampire/i,"vampire"],[/幽魂|怨灵|wraith/i,"wraith"],
  [/幽灵|鬼魂|ghost|specter/i,"ghost"],[/史莱姆|软泥|凝胶怪|ooze|slime/i,"ooze"],
  [/火元素|fire elemental/i,"fire"],[/水元素|water elemental/i,"water"],
  [/土元素|地元素|earth elemental/i,"earth"],[/气元素|风元素|air elemental/i,"air"],
  [/小魔鬼|\bimp\b/i,"imp"],[/恶魔|魔鬼|邪魔|\b(demon|devil|fiend)/i,"fiend"],
  [/妖精|小仙子|\b(fey|fairy|pixie)\b/i,"fey"],[/天使|天界生物|\bangel/i,"celestial"],
  [/魔像|构装|golem|construct/i,"construct"],[/异怪|aberration/i,"aberration"],
  [/巨龙|幼龙|雏龙|[黑白红绿蓝铜银金]龙|^龙$|\bdragon\b/i,"dragon"],
  [/蜘蛛|spider/i,"spider"],[/甲虫|beetle/i,"insect"],
  [/蝙蝠|\bbat\b/i,"bat"],[/巨猿|猩猩|\bape\b|gorilla/i,"giant-ape"],
  [/鹰|\beagle/i,"giant-eagle"],[/狼(?!人)|\bwolf\b|\bwolves\b/i,"wolf"],
  [/熊|\bbear\b/i,"brown-bear"],[/野猪|\bboar/i,"boar"],
  [/巨鼠|老鼠|\brat\b/i,"rat"],[/蛇|蟒|snake|viper/i,"snake"],[/鲨|shark/i,"shark"],[/猫|\bcat\b/i,"cat"],
  [/死灵法师|亡灵法师|necromancer/i,"necromancer"],[/邪教|教徒|cultist/i,"cultist"],
  [/刺客|杀手|assassin/i,"assassin"],[/猎手|猎人|hunter/i,"hunter"],[/弓手|弓箭手|射手|archer/i,"archer"],
  [/守卫|卫兵|士兵|近卫|巡卫|guard|soldier/i,"soldier"],[/强盗|山贼|匪徒|盗匪|bandit/i,"bandit"],
  [/暴徒|打手|恶棍|thug/i,"thug"],[/法师|巫师|\b(mage|wizard)\b/i,"male-wizard"],
];

export function miniature(unit:Unit, party:PartyMember[]) {
  if(unit.miniature_form) return sprite(unit.miniature_form);
  const member=party.find(c=>c.id===unit.id);
  if(member) {
    const role=member.dnd?.class_id;
    const ai=member.mode==="ai" && !unit.human && (member.companion_id || unit.companion_id);
    const specific=ai && (member.theaterSprite || sprite(`${ai}-${role}`));
    if(specific) return specific;
    if(!role && member.dnd?.species==="dwarf") return sprite("dwarf");
    return sprite(`${member.portrait_style ?? "male"}-${role}`);
  }
  if(/地精|哥布林|goblin/i.test(unit.name) && !/大地精|熊地精|hobgoblin/i.test(unit.name))
    return /守卫|卫兵|近卫|guard/i.test(unit.name) ? guard : scout;
  const match=names.find(([pattern])=>pattern.test(unit.name));
  return match && sprite(match[1]);
}
