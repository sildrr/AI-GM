"""Stable catalog IDs for the battle spell list in 战斗框架.md §3.3."""

BATTLE_SPELL_ALIASES = {
    "freezing-sphere": "otiluke-s-freezing-sphere",
    "arcane-hand": "bigby-s-hand",
    "tasha-s-hideous-laughter": "hideous-laughter",
    "acid-arrow": "melf-s-acid-arrow",
}

BATTLE_SPELLS = (
    frozenset("""
    acid-splash aid animal-shapes antimagic-field antipathy-sympathy arcane-vigor armor-of-agathys
    arms-of-hadar aura-of-life aura-of-purity aura-of-vitality bane banishing-smite barkskin
    beacon-of-hope befuddlement bestow-curse bigby-s-hand blade-barrier blade-ward bless blight
    blinding-smite blindness-deafness blur burning-hands call-lightning calm-emotions
    chain-lightning chill-touch chromatic-orb circle-of-death circle-of-power cloud-of-daggers
    cloudkill color-spray command compulsion cone-of-cold confusion conjure-animals
    conjure-barrage conjure-celestial conjure-elemental conjure-fey conjure-minor-elementals
    conjure-volley conjure-woodland-beings continual-flame counterspell create-or-destroy-water
    crusader-s-mantle cure-wounds dancing-lights darkness darkvision daylight death-ward
    delayed-blast-fireball destructive-wave disintegrate dissonant-whispers divine-favor
    dispel-magic divine-smite divine-word dominate-monster dominate-person dragon-s-breath earthquake
    eldritch-blast elemental-weapon ensnaring-strike entangle evard-s-black-tentacles
    expeditious-retreat eyebite faerie-fire false-life fear find-familiar finger-of-death
    fire-bolt fire-shield fire-storm fireball flame-blade flame-strike flaming-sphere
    flesh-to-stone fly fog-cloud fount-of-moonlight freedom-of-movement giant-insect glibness
    globe-of-invulnerability grasping-vine grease greater-invisibility greater-restoration
    guiding-bolt hail-of-thorns harm haste heal healing-word hellish-rebuke heroism hex
    hold-monster hold-person holy-aura hunger-of-hadar hunter-s-mark ice-knife ice-storm
    incendiary-cloud inflict-wounds insect-plague invisibility jallarzi-s-storm-of-radiance
    lesser-restoration light lightning-arrow lightning-bolt longstrider magic-missile magic-weapon
    mage-armor mass-cure-wounds mass-heal mass-healing-word melf-s-acid-arrow meteor-swarm mind-sliver
    mind-spike mirror-image misty-step moonbeam mordenkainen-s-sword otiluke-s-freezing-sphere
    phantasmal-killer poison-spray polymorph power-word-fortify power-word-heal power-word-kill
    power-word-stun prayer-of-healing prismatic-spray prismatic-wall produce-flame
    protection-from-energy protection-from-poison ray-of-enfeeblement ray-of-frost ray-of-sickness
    regenerate resistance revivify sacred-flame sanctuary scorching-ray searing-smite
    see-invisibility shatter shield shield-of-faith shillelagh shining-smite shocking-grasp
    silence sleep sleet-storm slow sorcerous-burst spare-the-dying spike-growth spirit-guardians
    spiritual-weapon staggering-smite starry-wisp steel-wind-strike stinking-cloud stoneskin
    summon-aberration summon-beast summon-celestial summon-construct summon-dragon
    summon-elemental summon-fey summon-fiend summon-undead sunbeam sunburst swift-quiver telekinesis
    synaptic-static tasha-s-hideous-laughter thorn-whip thunderclap thunderous-smite thunderwave
    time-stop toll-the-dead true-seeing true-strike tsunami vampiric-touch vicious-mockery
    vitriolic-sphere wall-of-fire wall-of-ice wall-of-thorns warding-bond web weird witch-bolt
    word-of-radiance wrathful-smite yolande-s-regal-presence
    """.split())
    | frozenset(BATTLE_SPELL_ALIASES)
    | frozenset(BATTLE_SPELL_ALIASES.values())
)


def battle_spell(key):
    return key in BATTLE_SPELLS
