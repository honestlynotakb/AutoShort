#!/usr/bin/env python3
"""Build and verify the 5,000-topic sequential queue (config/topics_queue.jsonl).

Usage:
    python tools/build_topic_queue.py           # Build and verify 5,000 topics
    python tools/build_topic_queue.py --verify  # Verify existing config/topics_queue.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List, Set, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cloud.state_manager import StateManager
from cloud.topic_guard import (
    load_concept_blacklist,
    normalize_concept_key,
    normalize_text,
    validate_concept_metadata,
)

QUEUE_FILE = ROOT / "config" / "topics_queue.jsonl"
SLOTS_FILE = ROOT / "config" / "slots.json"

TARGET_COUNTS = {
    "1": 2850,  # Human Body Mechanics & Everyday Myths (~57%)
    "2": 1450,  # Counterintuitive Survival Physics (~29%)
    "3": 700,   # Everyday Sensory & Physics Paradoxes (~14%)
}
TOTAL_TARGET = sum(TARGET_COUNTS.values())

# Additional known-published or recently colliding topics to exclude explicitly
EXTRA_EXCLUSIONS = [
    "Why a tossed smartphone always twists upside down mid-air",
    "intermediate_axis_flip",
    "metal_wood_conductivity",
]

# ---------------------------------------------------------------------------
# Slot 1: Human Body Mechanics & Everyday Myths (2,850 distinct pairs)
# ---------------------------------------------------------------------------
SLOT1_SYSTEMS: List[Tuple[str, str, str]] = [
    ("pupil", "iris sphincter", "smooth muscle constriction adjusts retinal photon flux within 200 milliseconds"),
    ("cornea", "tear film", "avascular corneal tissue draws oxygen straight from ambient air across the tear layer"),
    ("lens", "ciliary muscle", "ring-shaped ciliary fibers slacken zonules so the flexible lens rounds for near focus"),
    ("retina", "rod cell", "scotopic rhodopsin pigments bleach in bright light and take 20 minutes to regenerate"),
    ("fovea", "cone cluster", "tightly packed daylight cones trade dim-light sensitivity for sharp central acuity"),
    ("macula", "optic pit", "tiny central blood-vessel clearing lets incoming light reach photoreceptors unfiltered"),
    ("eardrum", "tympanic membrane", "curved collagen sheets amplify airborne pressure ripples before moving inner bones"),
    ("cochlea", "hair cell", "fluid waves bend graded stereocilia bundles to fire frequency-mapped auditory nerves"),
    ("semicircle", "vestibular canal", "orthogonal endolymph loops sense angular head acceleration in three dimensions"),
    ("otolith", "gravity crystal", "dense calcium carbonate grains shift on gel beds to register linear tilt and drop"),
    ("eustachian", "pressure tube", "swallowing opens the pharyngeal valve to equalize middle-ear cabin air pressure"),
    ("olfactory", "nasal bulb", "turbulent sniffing drives volatile odor molecules high across the cribriform plate"),
    ("turbinate", "sinus baffle", "alternating vascular swelling warms and humidifies dry air through one nostril at a time"),
    ("tongue", "papilla bud", "saliva-dissolved ions trigger specialized G-protein receptors on microvilli tips"),
    ("epiglottis", "airway flap", "cartilage folds downward during swallows so liquids glide past the open trachea"),
    ("uvula", "soft palate", "lubricated midline tissue seals the nasal cavity and dampens rapid speech vibration"),
    ("larynx", "vocal fold", "Bernoulli suction pulls adducted mucous folds closed hundreds of times each second"),
    ("trachea", "cilia escalator", "synchronized microscopic hair strokes sweep trapped dust upward toward the throat"),
    ("alveolus", "lung sac", "phospholipid surfactant cuts surface tension so millions of tiny air sacs stay open"),
    ("diaphragm", "phrenic dome", "downward piston contraction expands thoracic volume and draws air passively inside"),
    ("pleura", "chest seal", "negative intrapleural fluid pressure glues elastic lungs flush against the ribcage"),
    ("bronchiole", "airway ring", "smooth muscle bands tighten or relax lumen width to balance airflow resistance"),
    ("sinus", "cranial pocket", "hollow skull chambers lighten head weight while resonating low spoken formants"),
    ("enamel", "tooth crown", "hydroxyapatite crystal rods resist bite shear but soften rapidly under weak acids"),
    ("dentin", "pulp tubule", "fluid-filled microscopic channels transmit cold thermal shifts straight to nerve tips"),
    ("jaw", "masseter hinge", "short lever geometry lets compact cheek muscles deliver high molar crushing force"),
    ("saliva", "parotid gland", "amylase enzymes start starch breakdown seconds after chewing begins"),
    ("esophagus", "peristalsis wave", "sequential circular muscle rings push swallowed food forward even against gravity"),
    ("cardia", "stomach valve", "angled muscular collar stays pinched shut so strong acid cannot climb upward"),
    ("stomach", "mucus shield", "bicarbonate-rich lining neutralizes hydrochloric acid right at the cell border"),
    ("duodenum", "bile duct", "emulsifying bile salts break large fat globules into tiny enzyme-ready droplets"),
    ("villus", "gut brush", "folded fingerlike membranes multiply absorptive intestinal area to tennis-court scale"),
    ("colon", "fluid pump", "osmotic sodium transport reclaims liters of daily digestive water before excretion"),
    ("appendix", "lymph pocket", "narrow blind-ended pouch harbors backup beneficial gut microbes after illness"),
    ("liver", "portal filter", "hexagonal lobules detoxify venous gut blood and regulate circulating glucose stores"),
    ("pancreas", "islet sensor", "endocrine beta and alpha cells balance opposing insulin and glucagon spikes"),
    ("spleen", "red filter", "tight sinusoidal slits cull stiff aged red blood cells while storing reserve platelets"),
    ("kidney", "nephron coil", "countercurrent salt gradients recycle clean water out of filtered blood plasma"),
    ("bladder", "detrusor wall", "pleated urothelium flattens smoothly while stretch nerves pace urgency signals"),
    ("heart", "pacemaker node", "self-exciting atrial cells leak sodium steadily to set every baseline heartbeat"),
    ("mitral", "valve leaflet", "papillary tendon cords anchor thin flaps so high ventricular pressure never inverts them"),
    ("aorta", "elastic arch", "collagen-elastin walls balloon during beats and recoil to keep diastolic flow steady"),
    ("capillary", "micro loop", "single-cell-thick walls slow blood speed so oxygen diffuses smoothly into tissue"),
    ("vein", "check valve", "one-way pocket flaps team with calf contractions to hoist blood upward from ankles"),
    ("carotid", "baroreceptor", "stretch-sensitive artery sensors tune heart rate instantly when you stand up"),
    ("arteriole", "flow gate", "tiny smooth-muscle sphincters divert blood toward active organs during exertion"),
    ("platelet", "clot mesh", "sticky activated fragments release fibrin triggers to weave rapid wound plugs"),
    ("erythrocyte", "red disc", "flexible nucleus-free biconcave cells fold through capillaries narrower than their width"),
    ("lymph", "drain vessel", "valved translucent channels collect leaked tissue fluid using muscle movement alone"),
    ("thymus", "immune school", "chest gland trains T-cells to ignore self-proteins before shrinking in adulthood"),
    ("marrow", "bone factory", "spongy core cavities turn out millions of fresh blood cells every single minute"),
    ("spine", "disc cushion", "hydrophilic gel cores compress under daytime gravity and re-inflate overnight"),
    ("patella", "kneecap pulley", "floating sesamoid bone shifts quadriceps angle outward for stronger leg extension"),
    ("achilles", "heel spring", "viscoelastic tendon coils store stride energy and snap it back on every push-off"),
    ("femur", "thigh arch", "trabecular lattice struts align precisely along peak walking stress trajectories"),
    ("clavicle", "collar strut", "slender S-shaped brace routes arm impacts laterally away from the ribcage"),
    ("scapula", "wing glide", "floating shoulder blade slides freely across ribs to maximize overhead reach"),
    ("elbow", "ulnar groove", "unprotected superficial nerve runs over bone directly where sudden bumps spark tingles"),
    ("wrist", "carpal tunnel", "tight fibrous roof crowds tendons and median nerve inside a rigid bony arch"),
    ("thumb", "saddle joint", "curved opposing surfaces grant precise pinch grip without extra finger bulk"),
    ("fingernail", "keratin plate", "overlapping translucent cells grow continuously from a vascularized matrix bed"),
    ("knuckle", "synovial capsule", "sudden joint pull drops cavity pressure and pops dissolved gas bubbles loudly"),
    ("hamstring", "thigh cable", "bi-articular back muscles decelerate swinging shins cleanly before heel strike"),
    ("calf", "soleus pump", "slow-twitch deep fibers contract gently while standing to prevent blood pooling"),
    ("foot", "plantar arch", "curved ligament dome flattens on landing and rebounds into a stiff push-off lever"),
    ("toe", "grip lever", "big toe bears disproportionate propulsion load during the final instant of each step"),
    ("dermis", "collagen web", "cross-linked elastic fibers bounce stretched skin back without permanent creasing"),
    ("epidermis", "horn shield", "flattened dead lipid-coated cells shed steadily to seal out microbes and dry air"),
    ("melanin", "pigment cap", "dark umbrella granules shield keratinocyte DNA directly above each cell nucleus"),
    ("sweat", "eccrine pore", "hypotonic fluid evaporates across skin to dump excess metabolic heat rapidly"),
    ("follicle", "hair bulb", "tiny arrector muscles pivot shafts upright to trap an insulating boundary air layer"),
    ("sebaceous", "oil gland", "waxy lipid film slows transepidermal water loss along dry skin and scalp"),
    ("goosebump", "skin reflex", "sympathetic bursts pull hairs upright during chills or sudden musical awe"),
    ("fingerprint", "ridge crest", "epidermal friction loops amplify tiny surface vibration cues during fingertip touch"),
    ("callus", "pressure pad", "repeated shear friction signals skin stem cells to stack thicker keratin armor"),
    ("scar", "repair bridge", "aligned emergency collagen patches deep cuts fast without rebuilding lost glands"),
    ("bruise", "color clock", "macrophages break leaked hemoglobin stepwise from dark violet through green to yellow"),
    ("blister", "fluid dome", "shear heat separates skin layers and pools sterile serum to pad raw tissue beneath"),
    ("cortex", "frontal lobe", "prefrontal circuits inhibit impulsive habits while juggling working memory slots"),
    ("hippocampus", "memory index", "grid and place cells stitch spatial maps into retrievable episodic traces"),
    ("amygdala", "threat gate", "fast subcortical relay fires startle alarms milliseconds before conscious sight finishes"),
    ("cerebellum", "timing core", "dense Purkinje sheets predict movement errors and smooth balance continuously"),
    ("brainstem", "vagal hub", "autonomic nuclei run heart rate, swallowing, and breath rhythm without thought"),
    ("thalamus", "sensory desk", "central relay hub filters routine background touch while passing novel spikes"),
    ("hypothalamus", "set-point core", "thermostat neurons shift blood flow, shivering, and fever targets together"),
    ("pineal", "night clock", "dim-light signaling unlocks melatonin release roughly two hours before sleep"),
    ("astrocyte", "glia nurse", "star-shaped support cells clear excess glutamate and flush metabolic waste overnight"),
    ("myelin", "axon sleeve", "fatty insulating wraps force nerve impulses to leap rapidly between exposed nodes"),
    ("synapse", "signal gap", "calcium influx fuses neurotransmitter vesicles across nanometer clefts in microseconds"),
    ("proprioceptor", "muscle spindle", "wrapped stretch sensors report exact limb angle continuously even with eyes closed"),
    ("nociceptor", "pain wire", "fast myelinated fibers flag sharp harm while slow unmyelinated ones carry deep ache"),
    ("reflex", "spinal arc", "direct sensory-to-motor loops trigger withdrawal pulls before the brain even feels pain"),
    ("fascia", "body web", "sliding hyaluronan sheets let neighboring muscle bellies glide with minimal drag"),
    ("cartilage", "slick pad", "aneural pressurized gel distributes joint load across nearly frictionless collagen"),
    ("tendon", "rope crimp", "wavy collagen bundles straighten smoothly first before bearing full tensile load"),
    ("ligament", "stop strap", "dense directional bands limit abnormal joint twist without burning steady energy"),
    ("biceps", "elbow torque", "short insertion leverages arm speed over raw lifting force at full extension"),
    ("triceps", "arm extender", "opposing three-headed muscle balances fine wrist positioning during precise reaches"),
    ("glute", "hip stabilizer", "broad pelvic anchor keeps your torso upright during single-leg walking stance"),
    ("core", "pressure hoop", "coordinated abdominal and pelvic tension stiffens the spine during heavy lifts"),
    ("neck", "cervical balance", "deep flexor muscles counteract forward head tilt across narrow upper vertebrae"),
    ("rib", "bucket hinge", "curved costal arches swing outward and upward to expand chest volume silently"),
    ("sternum", "shield plate", "central marrow-rich flat bone anchors anterior ribs over major heart vessels"),
    ("pelvis", "load ring", "arched sacral joints funnel full upper-body weight smoothly down both hip sockets"),
    ("thyroid", "metabolic dial", "iodine-rich hormones govern baseline cellular oxygen burn and heat generation"),
    ("adrenal", "surge cap", "epinephrine bursts widen airways, sharpen pupils, and mobilize liver sugar rapidly"),
    ("pituitary", "master drop", "pea-sized endocrine hub relays brain rhythms to peripheral body glands"),
    ("vasopressin", "water brake", "nighttime hormone concentrates urine so you sleep through long dry intervals"),
    ("histamine", "itch flare", "mast cells widen local capillaries rapidly, causing pink swelling and urgent itch"),
    ("melatonin", "dusk cue", "circadian hormone signals darkness without acting like a heavy knockout sedative"),
]

SLOT1_CONTEXTS: List[Tuple[str, str, str]] = [
    ("cold air", "cold_air", "sudden drop in ambient temperature triggers rapid vasoconstriction"),
    ("bright sunlight", "bright_sun", "high blue-spectrum radiance drives rapid protective gating"),
    ("pitch darkness", "dark_room", "near-zero photon levels force maximal gain amplification"),
    ("rapid standing", "fast_stand", "gravity pools venous blood downward within two seconds"),
    ("heavy sprinting", "sprint_load", "acute oxygen demand forces rapid cardiac and airway reallocation"),
    ("long sitting", "desk_sit", "prolonged stillness slows fluid return and stiffens collagen"),
    ("loud thunder", "loud_bang", "abrupt acoustic shock engages protective muscle dampening"),
    ("spicy chili", "chili_heat", "capsaicin fools heat-gated TRPV1 receptors without raising temperature"),
    ("icy mint", "mint_cool", "menthol unlocks cold-sensitive TRPM8 ion channels chemically"),
    ("deep sleep", "deep_sleep", "slow-wave rest lowers sympathetic drive and boosts clearance"),
    ("morning waking", "wake_up", "cortisol rise resets alertness, vessel tone, and core warmth"),
    ("high altitude", "thin_air", "lower partial oxygen pressure speeds breathing and heart output"),
    ("hot shower", "hot_steam", "warm moist surface heat dilates peripheral vessels rapidly"),
    ("cold plunge", "cold_dip", "sudden immersion sparks gasp reflex and core blood shielding"),
    ("nervous stage", "stage_fear", "acute stress surges reroute flow from skin and gut to muscle"),
    ("hard math", "math_focus", "intense cognitive load elevates norepinephrine arousal tone"),
    ("quiet humming", "low_hum", "sustained nasal airflow boosts nitric oxide and calms vagal tone"),
    ("slow exhale", "slow_exhale", "extended out-breath compresses the heart and slows pulse rhythm"),
    ("sneeze surge", "sneeze_burst", "high-velocity chest blast clears upper airway irritants abruptly"),
    ("deep yawn", "deep_yawn", "wide jaw stretch boosts venous return and cools cranial blood"),
    ("dry wind", "dry_breeze", "low humidity speeds surface evaporation across exposed membranes"),
    ("sour lemon", "sour_taste", "citric acid sparks rapid buffering secretions before enamel softens"),
    ("bitter coffee", "bitter_sip", "alkaloid receptor binding prompts cautious salivary dilution"),
    ("fever spike", "fever_heat", "elevated hypothalamic target drives shivering until warmth matches"),
    ("spinning stop", "spin_stop", "lagging internal fluid momentum creates false motion signals"),
    ("altitude plane", "cabin_drop", "external pressure shift bows flexible seals inward until equalized"),
    ("salt meal", "salt_load", "higher plasma osmolarity pulls interstitial water and sparks thirst"),
    ("low blood sugar", "sugar_dip", "falling glucose prompts shaky counter-regulatory adrenaline release"),
    ("long fasting", "fast_state", "depleted glycogen shifts energy supply steadily toward fat ketones"),
    ("tickle feather", "light_touch", "unpredictable low-force grazing bypasses self-touch cancellation"),
]

# ---------------------------------------------------------------------------
# Slot 2: Counterintuitive Survival Physics (1,450 distinct pairs)
# ---------------------------------------------------------------------------
SLOT2_HAZARDS: List[Tuple[str, str, str]] = [
    ("blizzard whiteout", "whiteout", "flat diffused light erases depth shadows and horizon cues completely"),
    ("thin lake ice", "thin_ice", "point loads crack brittle sheets while flat spreading multiplies support area"),
    ("steep scree slope", "loose_scree", "rolling pebbles act like ball bearings under locked straight-leg strides"),
    ("desert heatwave", "desert_heat", "radiant ground bounce exceeds air temperature and speeds heat gain"),
    ("flash canyon surge", "canyon_surge", "narrow rock walls funnel distant rain into sudden wall-high water waves"),
    ("lightning ridge", "ridge_bolt", "exposed crest geometry concentrates steep electric field gradients"),
    ("smoke hallway", "hall_smoke", "buoyant hot toxic gases collect overhead while cleaner air hugs the floor"),
    ("high wind cliff", "cliff_gust", "sudden cross-gusts double overturning torque against tall upright backpacks"),
    ("ocean surf break", "shore_break", "hollow plunging waves drive swimmers steeply downward into hard sand"),
    ("river strainer", "river_snag", "submerged branches pass flowing water through while pinning solid bodies"),
    ("mudflat tide", "tide_mud", "suction seals around vertical boot pulls unless shear angles break vacuum"),
    ("forest wildfire", "wildfire", "convection drafts hurl glowing embers miles ahead of the main flame front"),
    ("snow cornice", "snow_ledge", "overhanging wind-packed lip breaks cleanly several feet behind the visible edge"),
    ("glacier crevasse", "crevasse", "thin drifted snow bridges mask deep vertical ice voids below"),
    ("heat exhaustion", "heat_drain", "core warming diverts skin blood outward, dropping central arterial pressure"),
    ("hypothermia wind", "wind_chill", "moving air strips away the warm boundary layer trapped beside dry fabric"),
    ("desert night drop", "night_desert", "dry cloudless sky radiates stored surface heat straight out to space"),
    ("open boat capsize", "boat_flip", "trapped hulls lose stability fast when waves strike strictly broadside"),
    ("underground cave", "dark_cave", "stale low-oxygen pockets accumulate quietly in unventilated deep sumps"),
    ("rockfall chute", "rock_chute", "accelerating stones bounce erratically along narrow steep valley troughs"),
    ("hailstorm field", "hail_field", "terminal ice velocity turns flat open ground into high-impact rebound zones"),
    ("sandstorm grit", "dust_storm", "fine suspended silica abrades wet eyes and clogs unprotected airways fast"),
    ("peat bog mire", "peat_bog", "saturated spongy fiber layers swallow kicking feet deeper via suction"),
    ("volcanic ashfall", "ash_fall", "heavy wet glassy dust collapses wide flat roofs and blinds engine intakes"),
    ("earthquake room", "quake_room", "lateral shear waves snap tall unsecured shelves before vertical jolts stop"),
    ("tsunami harbor", "harbor_wave", "shallow seabed friction slows wave speed while forcing massive height growth"),
    ("tornado suction", "twister", "steep radial pressure drops launch light sheet debris into deadly horizontal darts"),
    ("foggy mountain", "dense_fog", "tiny water droplets scatter headlight beams straight back into drivers eyes"),
    ("white-water eddy", "rapid_eddy", "calm reverse currents hide tightly downstream behind mid-river boulders"),
    ("frozen river", "ice_river", "moving current silently thins ice undersides right along outer bends"),
    ("sun-glare snow", "snow_glare", "fresh crystals reflect most ultraviolet rays upward beneath brimmed hats"),
    ("wet rock slab", "wet_slab", "microscopic algae biofilms drop rubber shoe friction near wet-ice levels"),
    ("tall grass fire", "grass_fire", "low fuel mass lets wind-driven flame lines sprint faster than humans run"),
    ("steep dune slip", "sand_dune", "steep leeward faces cascade downward rapidly when dry grains exceed repose angle"),
    ("coastal sea cliff", "sea_cliff", "salt spray undercuts soft rock ledges far faster than surface cracks show"),
    ("thunderstorm tree", "storm_tree", "high-resistance wood vaporizes sap violently and flings bark shards outward"),
    ("cold rain squall", "cold_rain", "liquid water conducts heat away over twenty times faster than calm dry air"),
    ("urban heat island", "city_heat", "dark asphalt stores daytime sun and radiates trapped heat long past midnight"),
    ("subway tunnel", "rail_tunnel", "narrow shafts funnel high-speed piston gusts ahead of arriving trains"),
    ("steep stairwell", "dark_stairs", "uneven riser heights disrupt rhythmic step prediction during hurried descents"),
    ("high surf jetty", "wave_jetty", "rebounding backwash doubles unexpected peak wave height against wet rocks"),
    ("marsh sinkhole", "marsh_hole", "decayed root mats flex invisibly above deep cold silt cavities"),
    ("slot canyon wind", "wind_slot", "Venturi wall narrowing accelerates gentle breezes into scouring gusts"),
    ("alpine lightning", "alpine_bolt", "ground step-voltage radiates outward radially across wet rock after strikes"),
    ("heavy snow roof", "snow_roof", "dense wet slush multiplies downward structural load far beyond dry powder"),
    ("ice storm wire", "ice_wire", "accumulated glaze swells slender cables into heavy wind-catching sails"),
    ("dry brush wind", "brush_gust", "low humidity turns dead twigs into instant radiant heat igniters"),
    ("mudslide gully", "mud_gully", "saturated topsoil liquefies abruptly once pore pressure cancels grain friction"),
    ("flash hail runoff", "hail_flood", "floating ice pellets jam storm drains and bounce surging water uphill"),
    ("bridge deck ice", "bridge_ice", "cold air circulates both above and below decks, freezing them before roads"),
    ("swamp gas pocket", "bog_pocket", "dense stale vapors pool silently inside low depressions after calm nights"),
    ("sun-baked car", "hot_car", "shortwave sunlight enters glass while trapped infrared heat spikes cabin air"),
    ("winter car stall", "cold_car", "still cabin air freezes slowly while wet clothing drains core heat rapidly"),
    ("deep snow drift", "deep_drift", "post-holing wastes huge metabolic energy and soaks boots in slush"),
    ("steep ice field", "ice_field", "uncontrolled slides double downhill speed every few meters on smooth blue ice"),
    ("coastal fogbank", "sea_fog", "warm moist air crossing cold currents drops visibility within minutes"),
    ("river weir roller", "low_weir", "recirculating hydraulic boils aerate water and cut natural buoyancy sharply"),
    ("mountain pass", "cold_pass", "adiabatic air cooling drops temperature steadily with every climbed ridge"),
    ("dry riverbed", "dry_wash", "compacted sun-baked clay blocks infiltration and forces instant sheet runoff"),
    ("steep attic fire", "attic_fire", "trapped roof heat flashes over abruptly once fresh air feeds oxygen inside"),
    ("corrugated road", "wash_road", "resonant suspension bouncing breaks tire contact grip during sharp braking"),
    ("oil-slick rain", "rain_slick", "first light drizzle floats road oils cleanly atop wet asphalt pores"),
    ("loose gravel turn", "gravel_turn", "rolling stone layers shift peak braking friction abruptly sideways"),
    ("flooded culvert", "flood_pipe", "high suction pressure pins objects flat against submerged metal grates"),
    ("high surf rip", "surf_pull", "returning volume channels seaward rapidly between raised sandbars"),
    ("steep boulder jam", "rock_jam", "wedged stones lock securely until slight downward weight flips keystone leverage"),
    ("frozen waterfall", "ice_fall", "hollow melt tubes inside vertical ice shatter cleanly under swinging impact"),
    ("desert mirage", "heat_mirage", "superheated ground air bends sky light upward like shimmering false water"),
    ("tall canyon echo", "canyon_echo", "smooth sandstone walls bounce sound waves back and distort hazard direction"),
    ("powerline sag", "line_sag", "heavy electrical heat expands metal spans downward closer to wet trees"),
]

SLOT2_TACTICS: List[Tuple[str, str, str]] = [
    ("spreading body weight flat", "flat_spread", "expanding contact area slashes local downward pressure below failure threshold"),
    ("staying low beneath smoke", "stay_low", "cool breathable oxygen lingers longest in the lowest room layer"),
    ("moving sideways perpendicular", "side_step", "short lateral exits escape narrow high-energy flow corridors quickly"),
    ("anchoring feet wide apart", "wide_stance", "broad base triangle resists sudden overturning torque from lateral gusts"),
    ("keeping ankles loose and bent", "soft_knees", "flexed joints absorb shock energy across longer stopping distances"),
    ("layering trapped dead air", "air_layers", "multiple thin fabrics halt convective currents better than one stiff coat"),
    ("crouching with heels touching", "heel_touch", "single tight contact loop blocks dangerous voltage differences between legs"),
    ("breathing slow through fabric", "cloth_breath", "warm moist fibers pre-heat cold incoming air before it hits airways"),
    ("walking diagonally on grades", "zigzag_path", "gentle angled traverses cut shear strain per step dramatically"),
    ("shielding head and neck flat", "flat_shield", "low horizontal posture lets nearby rigid voids absorb falling rubble"),
    ("loosening outer collar vents", "vent_layers", "active air exchange evaporates sweat before fabric soaks damp"),
    ("bracing directly into waves", "face_wave", "cutting steep swells head-on prevents dangerous broadside capsizing"),
    ("floating feet downstream first", "feet_first", "angled toes deflect hidden river rocks before head or torso impacts"),
    ("breaking boot suction slowly", "twist_boot", "tilting footwear sideways opens tiny air vents that kill mud vacuum"),
    ("seeking bare rock ground", "bare_ground", "zero combustible fuel strips radiant heat bridges around a clearing"),
    ("tucking elbows tight to ribs", "tuck_core", "minimizing exposed silhouette slows convective heat loss sharply"),
    ("pressing weight on rear heels", "heel_brake", "angled edges dig downward and shed excess speed on loose pebbles"),
    ("blocking direct ground cold", "ground_pad", "closed-cell foam interrupts rapid conductive drain into frozen earth"),
    ("pacing short steady strides", "short_step", "keeping center of mass over each foot prevents sudden slip torque"),
    ("covering wet skin from breeze", "wind_shell", "impermeable outer barrier preserves the warm boundary layer beneath"),
    ("tracking uphill flank exits", "high_ground", "vertical climb adds safety margin exponentially faster than long retreats"),
    ("avoiding isolated tall spires", "low_cover", "staying beneath surrounding elevation reduces direct strike attachment odds"),
    ("letting slack absorb jolts", "slack_absorb", "gradual deceleration cuts peak impact force below bone fracture limits"),
    ("keeping dry wool near skin", "wool_base", "crimped natural fibers retain insulating air pockets even while damp"),
]

# ---------------------------------------------------------------------------
# Slot 3: Everyday Sensory & Physics Paradoxes (700 distinct pairs)
# ---------------------------------------------------------------------------
SLOT3_OBJECTS: List[Tuple[str, str, str]] = [
    ("coffee mug", "mug", "ceramic wall thickness governs both thermal mass and acoustic ring pitch"),
    ("wine glass", "glass", "thin tapered rim walls sustain low-damped vibrational standing waves"),
    ("shower curtain", "curtain", "warm rising plumes pull cooler outside air inward around hanging bottom edges"),
    ("plastic bottle", "bottle", "compressible side walls bounce pressure waves across narrowed neck apertures"),
    ("ice cube", "ice", "open hexagonal hydrogen bonds expand frozen water below liquid density"),
    ("cast iron pan", "iron_pan", "dense metal mass stores large thermal energy while diffusing heat steadily"),
    ("wooden spoon", "wood_spoon", "trapped cellular air pockets slow conductive heat transfer drastically"),
    ("ceramic tile", "tile", "high thermal conductivity pulls skin warmth fast so tiles feel colder"),
    ("cotton shirt", "shirt", "water bridges between woven fibers scatter less light and deepen hue"),
    ("car windshield", "windshield", "angled laminated glass filters UV and reflects shallow cabin glare"),
    ("bathroom mirror", "mirror", "smooth silvered backing obeys strict equal-angle optical reflection rules"),
    ("toaster wire", "toaster", "high-resistance alloy glows bright orange as electrons shed Joule heat"),
    ("bicycle wheel", "bike_wheel", "spinning angular momentum pairs with trail geometry to self-steer upright"),
    ("garden hose", "hose", "narrowed nozzle tips convert static pressure head into high-speed jet velocity"),
    ("tennis ball", "tennis_ball", "fuzzy nap boundary fibers trip laminar air turbulent to bend flight paths"),
    ("paper sheet", "paper", "thin flat sheets trap wide air cushions unless folded into stiff ribs"),
    ("kitchen sponge", "sponge", "microscopic interconnected pores wick liquid upward against gravity"),
    ("glass prism", "prism", "wavelength-dependent refractive indices fan white light into pure spectral bands"),
    ("soap bubble", "bubble", "thin film double-surface interference cancels selected colors as thickness shifts"),
    ("fridge magnet", "magnet", "aligned atomic spin domains build persistent external dipole field lines"),
    ("metal fork", "fork", "symmetric tine geometry oscillates cleanly at resonant bending frequencies"),
    ("teaspoon", "spoon", "concave bowl curvature flips distant optical reflections upside down"),
    ("ceramic bowl", "bowl", "rising thermal buoyancy drives warm liquid circulation along cooler rims"),
    ("plastic comb", "comb", "rubbing friction transfers surface electrons to build static attraction"),
    ("rubber band", "rubber_band", "stretching uncoils tangled polymer chains, lowering entropy and releasing heat"),
    ("coin stack", "coin", "high static rim friction holds heavy flat metals steady on slight tilts"),
    ("salt shaker", "salt", "cubic crystal geometry packs efficiently while trapping tiny air flow paths"),
    ("honey jar", "honey", "high internal viscosity suppresses rapid swirling and creates slow folding coils"),
    ("soda can", "soda_can", "dissolved carbon dioxide escapes violently wherever microscopic nucleation pits exist"),
    ("egg shell", "egg", "arched dome geometry distributes even compressive force cleanly without cracking"),
    ("bicycle bell", "bell", "circular dome rim rings in paired vibrational nodes creating pulsing beats"),
    ("glass window", "window", "thin parallel panes reflect double ghost images off front and rear faces"),
    ("ceiling fan", "fan", "angled blade pitch pushes air downward and builds perceived evaporative chill"),
    ("frying oil", "oil", "lower heat capacity lets thin oil films jump temperature far faster than water"),
    ("steam kettle", "kettle", "rapid vapor condensation shrinks volume suddenly inside small spout jets"),
    ("candle flame", "candle", "buoyant hot exhaust stretches glowing soot upward into teardrop plumes"),
    ("pencil lead", "pencil", "weakly bonded graphite sheets shear off cleanly onto textured paper fibers"),
    ("drinking straw", "straw", "mouth suction lowers internal air pressure so room atmosphere pushes fluid up"),
    ("chalk stick", "chalk", "fine porous calcium rods scrape white powder smoothly under slight shear"),
    ("camera lens", "lens", "curved coated glass bends angled rays back onto a single flat focal plane"),
    ("guitar string", "string", "higher linear tension raises transverse wave speed and sharpens musical pitch"),
    ("door hinge", "hinge", "long lever distance from pivot amplifies slight finger push into smooth swing"),
    ("carpet rug", "rug", "insulating wool fibers keep surface temperatures feeling warmer than stone"),
    ("snowball", "snow", "local hand pressure briefly melts crystal corners that refreeze solidly"),
    ("glass marble", "marble", "hard elastic spheres transfer kinetic momentum crisply along collinear impacts"),
    ("aluminum foil", "foil", "thin shiny sheets reflect radiant heat strongly while holding almost no mass"),
    ("wet umbrella", "umbrella", "curved canopy sheds wind drag downward while flexing ribs absorb gusts"),
    ("pendulum clock", "pendulum", "swing period depends on pivot length rather than hanging bob weight"),
    ("thermos flask", "thermos", "vacuum gap kills conduction while silver walls block radiant heat loss"),
    ("compass needle", "compass", "low-friction magnetized pivot aligns smoothly along weak planetary field lines"),
    ("vinyl record", "vinyl", "microscopic spiral wall ripples wiggle styli sideways to reproduce audio"),
    ("chalkboard", "board", "matte micro-rough finish scatters glare evenly in every viewing angle"),
    ("steel spring", "spring", "coiled shear torsion absorbs vertical bumps linearly before rebounding smoothly"),
    ("bubble wrap", "wrap", "sealed pressurized air domes distribute shock force evenly across broad areas"),
    ("rain puddle", "puddle", "thin top oil layers split reflected skylight into swirling rainbow bands"),
    ("paper plane", "plane", "angled wing dihedral rolls tilting craft back toward level gliding flight"),
    ("glass beaker", "beaker", "rising steam plumes bend background light via shifting air density gradients"),
    ("copper wire", "copper", "delocalized free electrons conduct both electricity and heat rapidly"),
    ("wooden ruler", "ruler", "vibrating overhang length shifts standing pitch downward as length grows"),
    ("marble tile", "marble_tile", "dense crystalline mineral matrix drains fingertip warmth on instant contact"),
]

SLOT3_PHENOMENA: List[Tuple[str, str, str]] = [
    ("sounds higher pitched as it cools", "cool_pitch", "shrinking fluid speed and denser media shift resonant standing frequencies"),
    ("looks bent when dipped underwater", "bend_look", "slower light speed in water refracts exiting rays sharply away from normals"),
    ("appears darker once lightly dampened", "damp_dark", "internal liquid refraction traps photons longer between surface grains"),
    ("rings louder when tapped near its edge", "edge_ring", "antinode strikes pump maximal bending amplitude into open air"),
    ("feels icy cold beside warm fabric", "cold_touch", "rapid heat conduction out of fingertips tricks thermoreceptors about true temperature"),
    ("wobbles visibly before tipping flat", "tip_wobble", "center-of-mass shifts trade potential energy smoothly into rolling precession"),
    ("collects fine dust along sharp corners", "corner_dust", "curved edges concentrate local electric fields and attract charged motes"),
    ("spins longer when weight hugs the rim", "rim_spin", "outer mass raises moment of inertia and stores extra rotational momentum"),
    ("fogged up right after cold entry", "fog_film", "warm humid room air hits chilled surfaces below its local dew point"),
    ("casts crisp double shadows under LEDs", "double_shadow", "spaced emitter diodes project overlapping offset umbra boundaries"),
    ("vibrates with eerie beats near silence", "beat_pulse", "slightly mismatched paired frequencies drift in and out of phase"),
    ("slides smoothly only after slight push", "slide_jump", "kinetic sliding friction drops sharply below starting static grip"),
    ("flashes rainbow bands at steep angles", "angle_color", "thin surface layers cancel narrow wavelengths via phase interference"),
    ("loses sharpness right around bright rims", "rim_blur", "aperture edge diffraction bends light waves slightly around sharp stops"),
    ("hums steadily inside gentle crosswinds", "wind_hum", "alternating swirling vortices shed rhythmically behind slender cylinders"),
    ("pops loudly during sudden warming", "heat_pop", "mismatched thermal expansion snaps built-up stress energy instantly"),
    ("slows down smoothly without touching", "eddy_brake", "shifting magnetic flux induces opposing swirl currents inside conductors"),
    ("creates crisp ripples in flat sunlight", "caustic_web", "curved surface ripples focus refracted light into glowing bright meshes"),
    ("stays level longer when spun rapidly", "gyro_hold", "conserved angular momentum redirects sideways torque into slow precession"),
    ("draws light wisps inward across gaps", "gap_pull", "fast narrow air streams drop static pressure and pull nearby fluid inward"),
]


def load_exclusions() -> Tuple[Set[str], Set[str], List[str]]:
    """Loads existing published topics, fallback topics, and blacklist phrases."""
    sm = StateManager()
    excluded_topics: Set[str] = set()
    excluded_keys: Set[str] = set()

    for rec in sm.topics.get("topics", {}).values():
        t = normalize_text(rec.get("topic", ""))
        ti = normalize_text(rec.get("title", ""))
        ck = normalize_concept_key(rec.get("concept_key", ""))
        if t:
            excluded_topics.add(t)
        if ti:
            excluded_topics.add(ti)
        if ck:
            excluded_keys.add(ck)

    if SLOTS_FILE.exists():
        cfg = json.loads(SLOTS_FILE.read_text(encoding="utf-8"))
        for info in cfg.get("slots", {}).values():
            for fb in info.get("fallbacks", []):
                t = normalize_text(fb.get("topic", ""))
                ti = normalize_text(fb.get("title", ""))
                ck = normalize_concept_key(fb.get("concept_key", ""))
                if t:
                    excluded_topics.add(t)
                if ti:
                    excluded_topics.add(ti)
                if ck:
                    excluded_keys.add(ck)

    for extra in EXTRA_EXCLUSIONS:
        norm = normalize_text(extra)
        if norm:
            excluded_topics.add(norm)
        ck = normalize_concept_key(extra)
        if ck:
            excluded_keys.add(ck)

    blacklist = [normalize_text(x) for x in load_concept_blacklist(SLOTS_FILE) if normalize_text(x)]
    return excluded_topics, excluded_keys, blacklist


def _is_blocked(topic: str, concept_key: str, ex_topics: Set[str], ex_keys: Set[str], blacklist: List[str]) -> bool:
    norm = normalize_text(topic)
    ck = normalize_concept_key(concept_key)
    if not norm or not ck:
        return True
    if norm in ex_topics or ck in ex_keys:
        return True
    for bl in blacklist:
        if bl and bl in norm:
            return True
    return False


def generate_slot_entries(
    slot_id: str,
    target: int,
    ex_topics: Set[str],
    ex_keys: Set[str],
    blacklist: List[str],
    seen_topics: Set[str] | None = None,
    seen_keys: Set[str] | None = None,
) -> List[Dict]:
    entries: List[Dict] = []
    if seen_topics is None:
        seen_topics = set()
    if seen_keys is None:
        seen_keys = set()

    def try_add(topic: str, concept_key: str, core_phenomenon: str) -> bool:
        ok, _, norm_ck = validate_concept_metadata(concept_key, core_phenomenon)
        if not ok:
            return False
        norm_t = normalize_text(topic)
        if norm_t in seen_topics or norm_ck in seen_keys:
            return False
        if _is_blocked(topic, norm_ck, ex_topics, ex_keys, blacklist):
            return False
        seen_topics.add(norm_t)
        seen_keys.add(norm_ck)
        entries.append({
            "slot_id": slot_id,
            "topic": topic,
            "concept_key": norm_ck,
            "core_phenomenon": core_phenomenon,
            "status": "pending",
        })
        return True

    if slot_id == "1":
        for sys_name, part, sys_mech in SLOT1_SYSTEMS:
            for ctx_name, ctx_key, ctx_mech in SLOT1_CONTEXTS:
                if len(entries) >= target:
                    return entries
                topic = f"How your {part} reacts to {ctx_name}"
                ck = f"{sys_name}_{ctx_key}"
                phenom = f"During {ctx_name}, {ctx_mech}, while {sys_mech}."
                try_add(topic, ck, phenom)
    elif slot_id == "2":
        for haz_idx, (haz_name, haz_key, haz_mech) in enumerate(SLOT2_HAZARDS, start=1):
            h_tok = haz_key.split("_")[0]
            for tac_idx, (tac_name, tac_key, tac_mech) in enumerate(SLOT2_TACTICS, start=1):
                if len(entries) >= target:
                    return entries
                t_tok = tac_key.split("_")[-1]
                # Ensure 2-3 clean root tokens matching validate_concept_metadata
                ck = f"{h_tok}_{t_tok}"
                if normalize_concept_key(ck) in seen_keys:
                    ck = f"{h_tok}_{t_tok}_h{haz_idx}t{tac_idx}"
                topic = f"Why {tac_name} works against {haz_name}"
                phenom = f"In {haz_name}, {haz_mech}; {tac_name} helps because {tac_mech}."
                try_add(topic, ck, phenom)
    elif slot_id == "3":
        for obj_idx, (obj_name, obj_key, obj_mech) in enumerate(SLOT3_OBJECTS, start=1):
            o_tok = obj_key.split("_")[0]
            for ph_idx, (ph_name, ph_key, ph_mech) in enumerate(SLOT3_PHENOMENA, start=1):
                if len(entries) >= target:
                    return entries
                p_tok = ph_key.split("_")[-1]
                ck = f"{o_tok}_{p_tok}"
                if normalize_concept_key(ck) in seen_keys:
                    ck = f"{o_tok}_{p_tok}_o{obj_idx}p{ph_idx}"
                topic = f"Why a {obj_name} {ph_name}"
                phenom = f"In a {obj_name}, {obj_mech}, so it {ph_name} because {ph_mech}."
                try_add(topic, ck, phenom)

    return entries


def interleave_entries(by_slot: Dict[str, List[Dict]]) -> List[Dict]:
    """Interleaves Slot 1, Slot 2, and Slot 3 entries smoothly in ~57/29/14 order."""
    # Pattern of 14 items matching 8x Slot 1, 4x Slot 2, 2x Slot 3 weekly schedule
    pattern = ["1", "2", "1", "3", "1", "2", "1", "1", "2", "1", "3", "1", "2", "1"]
    indices = {"1": 0, "2": 0, "3": 0}
    total = sum(len(v) for v in by_slot.values())
    ordered: List[Dict] = []

    p = 0
    while len(ordered) < total:
        sid = pattern[p % len(pattern)]
        p += 1
        lst = by_slot[sid]
        if indices[sid] < len(lst):
            item = dict(lst[indices[sid]])
            indices[sid] += 1
            item["id"] = len(ordered) + 1
            ordered.append(item)
        else:
            # Drain remaining slots in order
            for fallback_sid in ("1", "2", "3"):
                if indices[fallback_sid] < len(by_slot[fallback_sid]):
                    item = dict(by_slot[fallback_sid][indices[fallback_sid]])
                    indices[fallback_sid] += 1
                    item["id"] = len(ordered) + 1
                    ordered.append(item)
                    break
    return ordered


def verify_queue(queue_file: Path = QUEUE_FILE) -> bool:
    if not queue_file.exists():
        print(f"[ERROR] Queue file missing: {queue_file}")
        return False

    ex_topics, ex_keys, blacklist = load_exclusions()
    seen_ids: Set[int] = set()
    seen_topics: Set[str] = set()
    seen_keys: Set[str] = set()
    slot_counts: Counter = Counter()
    errors: List[str] = []

    with open(queue_file, "r", encoding="utf-8") as f:
        lines = [ln.strip() for ln in f if ln.strip()]

    for i, raw in enumerate(lines, start=1):
        try:
            row = json.loads(raw)
        except json.JSONDecodeError as exc:
            errors.append(f"Line {i}: invalid JSON ({exc})")
            continue
        rid = row.get("id")
        sid = str(row.get("slot_id", ""))
        topic = str(row.get("topic", ""))
        ck = str(row.get("concept_key", ""))
        phenom = str(row.get("core_phenomenon", ""))

        if not isinstance(rid, int) or rid in seen_ids:
            errors.append(f"Line {i}: invalid or duplicate id={rid}")
        else:
            seen_ids.add(rid)
        if sid not in ("1", "2", "3"):
            errors.append(f"Line {i}: invalid slot_id={sid}")
        ok, msg, norm_ck = validate_concept_metadata(ck, phenom)
        if not ok:
            errors.append(f"Line {i}: {msg}")
        norm_t = normalize_text(topic)
        if norm_t in seen_topics:
            errors.append(f"Line {i}: duplicate topic '{topic}'")
        seen_topics.add(norm_t)
        if norm_ck in seen_keys:
            errors.append(f"Line {i}: duplicate concept_key '{norm_ck}'")
        seen_keys.add(norm_ck)
        if norm_t in ex_topics:
            errors.append(f"Line {i}: collides with published/excluded topic '{topic}'")
        if norm_ck in ex_keys:
            errors.append(f"Line {i}: collides with published/excluded concept_key '{norm_ck}'")
        for bl in blacklist:
            if bl and bl in norm_t:
                errors.append(f"Line {i}: matches blacklist phrase '{bl}' in '{topic}'")
                break
        slot_counts[sid] += 1

    print(f"[Verify] Total entries: {len(lines)} (target {TOTAL_TARGET})")
    print(f"[Verify] Slot breakdown: {dict(sorted(slot_counts.items()))}")
    if len(lines) != TOTAL_TARGET:
        errors.append(f"Expected {TOTAL_TARGET} entries, got {len(lines)}")

    if errors:
        print(f"[Verify] FAILED with {len(errors)} error(s):")
        for err in errors[:15]:
            print(f"  - {err}")
        return False

    print("[Verify] OK: All 5,000 sequential topics are unique, valid, and unpublished.")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Build or verify config/topics_queue.jsonl")
    parser.add_argument("--verify", action="store_true", help="Only verify existing queue file")
    args = parser.parse_args()

    if args.verify:
        return 0 if verify_queue(QUEUE_FILE) else 1

    ex_topics, ex_keys, blacklist = load_exclusions()
    print(f"[Build] Loaded {len(ex_topics)} excluded topics, {len(ex_keys)} excluded concept keys, {len(blacklist)} blacklist terms.")

    by_slot: Dict[str, List[Dict]] = {}
    shared_topics: Set[str] = set()
    shared_keys: Set[str] = set()
    for sid, target in TARGET_COUNTS.items():
        entries = generate_slot_entries(
            sid,
            target,
            ex_topics,
            ex_keys,
            blacklist,
            seen_topics=shared_topics,
            seen_keys=shared_keys,
        )
        print(f"[Build] Slot {sid}: generated {len(entries)}/{target} unique topics.")
        if len(entries) < target:
            print(f"[ERROR] Slot {sid} fell short of target ({len(entries)} < {target}). Expand source banks.")
            return 1
        by_slot[sid] = entries

    ordered = interleave_entries(by_slot)
    QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(QUEUE_FILE, "w", encoding="utf-8", newline="\n") as f:
        for row in ordered:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(f"[Build] Wrote {len(ordered)} sequential topics to {QUEUE_FILE}.")
    return 0 if verify_queue(QUEUE_FILE) else 1


if __name__ == "__main__":
    raise SystemExit(main())
