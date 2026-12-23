"""What each record type's subrecords mean. SCHEMA maps a type to {signature: field}; `decode` applies it.

Fields: Z (string), L/D/I (localized string from .strings/.dlstrings/.ilstrings; plain string in a plugin that
is not localized), F (form id), Fs (array of form ids), N (one number, struct code), S (struct: 'name:code' list,
where code is a struct code or F; a shorter subrecord leaves the trailing names out, a longer one is reported as
'_rest'), C (condition), Raw. `many=True` collects every occurrence in a list. G is a group of subrecords that
repeats (perk ranks, leveled entries, responses).

Subrecords without a field are listed by signature, as hex, under '_other', and those inside a component block
(BFCB name … BFCE) under '_components'[name], apart from the record's own of the same signature.

Names follow the record layouts as xEdit's Starfield definitions describe them; only the types below are decoded.
"""
import struct

OPERATORS = ('==', '!=', '>', '>=', '<', '<=')
RUN_ON = ('subject', 'target', 'reference', 'combat target', 'linked reference', 'quest alias', 'package data',
          'event data')
# CTDA type byte, below the operator; 0x04 (compare with a global) shows as the 'global' key
CONDITION_FLAGS = ((0x01, 'or'), (0x02, 'use_aliases'), (0x08, 'use_pack_data'), (0x10, 'swap_subject_target'))


class Context:
    def __init__(self, gid, strings, plugin, localized, edid='', exists=None):
        """`exists`: whether a 'plugin:local' key names a form; without it every non-zero id is taken for one."""
        self.gid, self.strings, self.plugin, self.localized, self.edid = gid, strings, plugin, localized, edid
        self.exists = exists or bool
        self.parameter_type = None          # a perk effect's, for reading its parameter

    def string(self, d, kind):
        if not self.localized or len(d) != 4:
            return _z(d)
        i, = struct.unpack('<I', d)
        s = self.strings.get(self.plugin, kind, i) if self.strings else None
        return f'<string {i:#x}>' if s is None else s


def _z(d):
    return d.split(b'\0')[0].decode('utf-8', 'replace')


class Field:
    def __init__(self, name, read, many=False):
        self.name, self.read, self.many = name, read, many


class G:
    """A repeating group: it starts at `start` and holds the following subrecords that have a field in `fields`,
    or, with `end`, everything up to that signature."""

    def __init__(self, name, start, fields, end=None):
        self.name, self.start, self.fields, self.end = name, start, fields, end


def Z(name, **k):
    return Field(name, lambda d, c: _z(d), **k)


def L(name, **k):
    return Field(name, lambda d, c: c.string(d, 'strings'), **k)


def D(name, **k):
    return Field(name, lambda d, c: c.string(d, 'dlstrings'), **k)


def I(name, **k):
    return Field(name, lambda d, c: c.string(d, 'ilstrings'), **k)


def F(name, **k):
    return Field(name, lambda d, c: c.gid(struct.unpack_from('<I', d)[0]), **k)


def Fs(name, **k):
    return Field(name, lambda d, c: [c.gid(x) for x, in struct.iter_unpack('<I', d[:len(d) & ~3])], **k)


def Raw(name, **k):
    return Field(name, lambda d, c: d.hex(), **k)


def N(name, code, **k):
    size = struct.calcsize('<' + code)
    return Field(name, lambda d, c: _number(struct.unpack_from('<' + code, d)[0]) if len(d) >= size else d.hex(), **k)


def _number(v):
    return float(f'{v:.7g}') if isinstance(v, float) else v


def S(name, spec, **k):
    items = [x.split(':') for x in spec.split()]

    def read(d, c):
        out, o = {}, 0
        for key, code in items:
            fmt = '<' + ('I' if code == 'F' else code)
            n = struct.calcsize(fmt)
            if o + n > len(d):
                break
            if key != '_':
                v = struct.unpack_from(fmt, d, o)
                out[key] = c.gid(v[0]) if code == 'F' else _number(v[0]) if len(v) == 1 else [_number(x) for x in v]
            o += n
        if o < len(d):
            out['_rest'] = d[o:].hex()
        return out

    return Field(name, read, **k)


def floats(name, keys, **k):
    return S(name, ' '.join(f'{x}:f' for x in keys.split()), **k)


def C(name='conditions'):
    """CTDA: the function is its index in the engine's condition table; names are not decoded.

    param1 and param2 are as the file writes them: a number or a form id in this plugin's numbering, by function.
    Where one names an existing form, param1_maybe_form / param2_maybe_form gives it as 'plugin:local'; for a numeric
    parameter that is a chance match. With use_aliases or use_pack_data the parameters are indices and have no
    _maybe_form."""

    def read(d, c):
        if len(d) < 28:
            return {'_rest': d.hex()}
        kind = d[0]
        out = {'function': struct.unpack_from('<H', d, 8)[0],
               'op': OPERATORS[kind >> 5] if kind >> 5 < len(OPERATORS) else str(kind >> 5)}
        if kind & 0x04:
            out['global'] = c.gid(struct.unpack_from('<I', d, 4)[0])
        else:
            out['value'] = _number(struct.unpack_from('<f', d, 4)[0])
        for bit, flag in CONDITION_FLAGS:
            if kind & bit:
                out[flag] = True
        p1, p2, on, ref = struct.unpack_from('<IIII', d, 12)
        for key, value in (('param1', p1), ('param2', p2)):
            out[key] = value
            if value and not kind & 0x0a:
                form = c.gid(value)
                if c.exists(form):
                    out[key + '_maybe_form'] = form
        if on:
            out['run_on'] = RUN_ON[on] if on < len(RUN_ON) else on
        if ref:
            out['reference'] = c.gid(ref)
        return out

    return Field(name, read, many=True)


def _actor_config(d, c):
    """ACBS. With the PC level multiplier flag (0x80) the level field is a multiplier of the player's level,
    times 1000, and is given as `level_mult`."""
    out = S('', 'flags:I xp_offset:h level:H calc_min:H calc_max:H disposition:h template_flags:H').read(d, c)
    if out.get('flags', 0) & 0x80 and 'level' in out:
        out = {'level_mult' if k == 'level' else k: v / 1000 if k == 'level' else v for k, v in out.items()}
    return out


def _planet_text(d, c):
    """HNAM of a PNDT body: eight length-prefixed strings, then the physics figures."""
    out, o = {}, 4
    for key in ('spectral_class', 'catalog_id', 'life', 'magnetosphere', 'mass_kg', 'kind', 'star', 'special'):
        n, = struct.unpack_from('<I', d, o)
        out[key] = _z(d[o + 4:o + 4 + n])
        o += 4 + n
    out.update(S('', 'perihelion:d star_distance:d density:f heat:f hydro:f inner_hz:f outer_hz:f peri_angle:f '
                     '_:4s start_angle:f year_days:f asteroids:I geostationary:I seed:I rings:I').read(d[o:], c))
    return out


def _biome(d, c):
    """PPBD: biome, chance, resources, then three counted lists (fauna, keywords, flora) and one not understood."""
    def ids(o):
        n, = struct.unpack_from('<I', d, o)
        return [c.gid(x) for x, in struct.iter_unpack('<I', d[o + 4:o + 4 + 4 * n])], o + 4 + 4 * n

    biome, chance, _, resources = struct.unpack_from('<IfII', d, 0)
    out = {'biome': c.gid(biome), 'chance': _number(chance), 'resource_generation': c.gid(resources)}
    out['fauna'], o = ids(16)
    out['keywords'], o = ids(o)
    n, size = struct.unpack_from('<II', d, o)
    o += 8
    if size != 9:
        raise IndexError(size)
    out['flora'] = []
    for k in range(n):
        flora, resource, frequency = struct.unpack_from('<IIB', d, o + 9 * k)
        out['flora'].append({'flora': c.gid(flora), 'resource': c.gid(resource), 'frequency': frequency})
    o += 9 * n
    if d[o:] != bytes(4):
        out['_rest'] = d[o:].hex()
    return out


def _effect_data(d, c):
    """A perk effect's DATA: an entry point, or an ability; a quest stage is left as hex."""
    if len(d) == 3:
        return {'entry_point': d[0], 'function': d[1], 'condition_tabs': d[2]}
    return {'ability': c.gid(struct.unpack('<I', d)[0])} if len(d) == 4 else d.hex()


def _parameter_type(d, c):
    c.parameter_type = d[0]
    return d[0]


def _effect_parameter(d, c):
    """EPFD, by the EPFT before it."""
    t = c.parameter_type
    if t == 1 and len(d) == 4:
        return _number(struct.unpack('<f', d)[0])
    if t == 2 and len(d) == 8:
        return [_number(x) for x in struct.unpack('<2f', d)]
    if t in (3, 4, 5, 9) and len(d) == 4:
        return c.gid(struct.unpack('<I', d)[0])
    if t == 6:
        return _z(d)
    if t == 7:
        return c.string(d, 'strings')
    if t == 8 and len(d) == 8:
        a, v = struct.unpack('<If', d)
        return {'actor_value': c.gid(a), 'value': _number(v)}
    return d.hex()


def _perk_data(d, c):
    """Category, skill group, (crew requirement,) flags."""
    keys = ('category', 'skill_group', 'flags') if len(d) == 3 else ('category', 'skill_group', 'crew', 'flags')
    out = dict(zip(keys, d))
    if len(d) > len(keys):
        out['_rest'] = d[len(keys):].hex()
    return out


def _gmst_value(d, c):
    """The type of a game setting is the first letter of its name."""
    kind = c.edid[:1]
    if kind == 's':
        return c.string(d, 'strings')
    if len(d) != 4 or kind not in 'fiub':
        return d.hex()
    v, = struct.unpack('<' + {'f': 'f', 'i': 'i', 'u': 'I', 'b': 'I'}[kind], d)
    return bool(v) if kind == 'b' else _number(v)


KEYWORDS = {'KWDA': Fs('keywords'), 'KSIZ': None}       # None: a count, nothing to report
BOUNDS = {'OBND': floats('bounds', 'x1 y1 z1 x2 y2 z2')}
PROPERTIES = {'PRPS': Field('properties', lambda d, c: [
    {'actor_value': c.gid(a), 'value': _number(v), 'curve': c.gid(k)}
    for a, v, k in struct.iter_unpack('<IfI', d[:len(d) - len(d) % 12])])}
ITEMS = {'COCT': None, 'CNTO': S('items', 'item:F count:i', many=True)}
PLACED = {
    'NAME': F('base'), 'DATA': floats('pos_rot', 'x y z rx ry rz'), 'XSCL': N('scale', 'f'),
    'XTEL': S('teleport', 'door:F x:f y:f z:f rx:f ry:f rz:f'), 'XESP': S('enable_parent', 'ref:F flags:B _:3s'),
    'XLKR': S('linked_refs', 'keyword:F ref:F', many=True), 'XLRT': Fs('location_ref_types'),
    'XLOC': S('lock', 'level:B _:3s key:F _:8s'), 'XEZN': F('encounter_zone'), 'XLCN': F('location'),
}
LEVELED = {
    'LVLD': N('chance_none', 'f'), 'LVLM': N('max_count', 'B'), 'LVLF': N('flags', 'H'),
    'LVLG': F('chance_none_global'), 'LLCT': None, 'CTDA': C(), **BOUNDS,
    'LVLO': G('entries', 'LVLO', {'LVLO': S('entry', 'level:H _:2s form:F count:H chance_none:B _:1s'),
                                  'COED': Raw('owner'), 'CTDA': C(), 'CITC': None, 'CIS1': Z('param1_text', many=True),
                                  'CIS2': Z('param2_text', many=True)}),
}
# the strings conditions may carry
CONDITION_TEXT = {'CITC': None, 'CIS1': Z('condition_text1', many=True), 'CIS2': Z('condition_text2', many=True)}

SCHEMA = {
    'CELL': {'FULL': L('name'), 'DATA': N('flags', 'H'), 'XCLC': S('grid', 'x:i y:i flags:I'), 'XLCN': F('location'),
             'LTMP': F('lighting_template'), 'XCAS': F('acoustic_space'), 'XCCM': F('sky_region'),
             'XCWT': F('water')},
    'REFR': PLACED,
    'ACHR': PLACED,
    'LCTN': {'FULL': L('name'), 'PNAM': F('parent_location'), 'XNAM': N('system_id', 'I'),
             'YNAM': N('planet_id', 'I'), **KEYWORDS},
    'STDT': {'ANAM': Z('name'), 'BNAM': floats('position_parsec', 'x y z'), 'DNAM': N('system_id', 'I'),
             'ENAM': S('color', 'r:B g:B b:B a:B'), 'SNAM': F('binary_star'), 'PNAM': F('sun_preset'),
             'HNAM': F('time_of_day'), 'FULL': L('full_name'), **KEYWORDS},
    'PNDT': {
        'FULL': L('name'), 'FNAM': F('surface_tree'), 'GNAM': N('scan_multiplier', 'f'), **KEYWORDS,
        'PPBD': Field('biomes', _biome, many=True),
        'BDST': G('body', 'BDST', end='BDED', fields={
            'BDST': None, 'BDED': None, 'ANAM': Z('name'), 'CNAM': N('body_type', 'B'),
            'ENAM': S('orbit', 'major_axis:d minor_axis:d aphelion:d eccentricity:d incline:d mean_orbit:d '
                               'axial_tilt:f rotation_velocity:f start_angle:f perihelion_angle:f '
                               'orbital_velocity:B geostationary:B _:6s'),
            'FNAM': S('orbited', 'gravity_well:d mass_earths:f radius_km:f surface_gravity:f _:4s'),
            'GNAM': S('galaxy', 'system_id:I parent_planet_id:I planet_id:I'),
            'HNAM': Field('details', _planet_text)}),
    },
    'GLOB': {'FLTV': N('value', 'f')},
    'GMST': {'DATA': Field('value', _gmst_value)},
    'NPC_': {
        'FULL': L('name'), 'SHRT': L('short_name'),
        'ACBS': Field('config', _actor_config),
        'RNAM': F('race'), 'CNAM': F('class'), 'ZNAM': F('combat_style'), 'VTCK': F('voice'),
        'TPLT': F('template'), 'INAM': F('death_item'), 'DOFT': F('outfit'), 'CRIF': F('crime_faction'),
        'SNAM': S('factions', 'faction:F rank:b', many=True), 'PRKZ': None,
        'PRKR': S('perks', 'perk:F rank:B', many=True), 'PKID': F('packages', many=True),
        'AIDT': Raw('ai_data'), **KEYWORDS, **ITEMS, **PROPERTIES, **BOUNDS,
    },
    'RACE': {'FULL': L('name'), 'DESC': D('description'), 'WNAM': F('skin'), 'GNAM': F('body_part_data'),
             'ATKR': F('attack_race'), **KEYWORDS, **PROPERTIES},
    'CSTY': {
        'CSGD': floats('general', 'offensive_mult defensive_mult group_offensive_mult equip_melee equip_magic '
                                  'equip_ranged equip_shout equip_unarmed equip_staff avoid_threat dodge_threat '
                                  'evade_threat heal_ally_distance jump_cost taunt_delay'),
        'CSME': floats('melee', 'attack_staggered power_attack_staggered power_attack_blocking bash bash_recoil '
                                'bash_attack bash_power_attack special_attack block_when_staggered '
                                'attack_when_staggered'),
        'CSRA': floats('ranged', 'accuracy throw advanced_throw flash throw_at_group close_grenade'),
        'CSCR': S('close_range', 'circle:f fallback:f flank_distance:f stalk_time:f charge_distance:f '
                                 'charge_throw:f charge_sprint:f charge_sideswipe:f charge_disengage:f '
                                 'throw_max_targets:I flank_variance:f retreat_chance:f retreat_distance:f'),
        'CSLR': floats('long_range', 'strafe adjust_range crouch wait range suppress retreat_chance '
                                     'retreat_hide_time retreat_distance'),
        'CSCV': floats('cover', 'search_distance suppression_sensitivity'),
        'CSFL': floats('flight', 'hover dive_bomb ground_attack hover_time ground_attack_time perch_attack '
                                 'perch_attack_time flying_attack'),
        'CSTN': floats('tunnel', 'cost chance max_distance speed min_time max_time maximum_time cooldown'),
        'CSSG': Raw('space_general'), 'DATA': N('flags', 'I'), 'UNAM': Fs('unam_forms'), 'TNAM': F('tnam_form'),
    },
    'WEAP': {
        'FULL': L('name'), 'DESC': D('description'), 'MODL': Z('model'),
        'WAIM': S('aim', 'sighted_transition:f ads_template:F aim_model:F accuracy_bonus:b has_scope:B '
                         'aim_assist:F optical_sight:F melee_aim_assist:F update_advanced:B orient_nodes:B '
                         'mark_targets:B reticle:I inverse_spread:B reticle_ignores_movement:B'),
        'WAM2': S('ammunition', 'ammo:F capacity:I ammo_list:F projectile:F casing:F projectiles:B '
                                'npcs_use_ammo:B impact_sounds:B'),
        'WDMG': S('damage', 'base:f range_min:f range_max:f out_of_range_mult:f crit_mult:f crit_effect:F '
                            'crit_on_death_only:B hit_behavior:B resistance:F skill:F low_g_point:f low_g_min:f '
                            'low_g_max:f high_g_point:f high_g_min:f high_g_max:f crit_chance_mult:f'),
        'DAMA': Field('damage_types', lambda d, c: [
            {'type': c.gid(t), 'amount': a, 'curve': c.gid(k)}
            for t, a, k in struct.iter_unpack('<III', d[:len(d) - len(d) % 12])]),
        'WFIR': S('firing', 'firing_type:B burst_count:B repeatable:B attack_seconds:f fire_seconds:f '
                            'attack_delay:f bolt_charge:f bolt_action:B no_case_eject:B shots_per_second:f '
                            'attack_anim_duration:f override_rate:B trigger_primary:f override_trigger:B '
                            'trigger_second:f staged_trigger:B dual_trigger:B burst_delay:f'),
        'WRLO': S('reload', 'seconds:f speed:f charging:B single:B'),
        'WFLG': S('flags', 'non_playable:B player_only:B no_normal_combat:B secondary:B cant_drop:B '
                           'minor_crime:B non_hostile:B bound:B npc_long_bursts:B npc_full_magazine_only:B '
                           'sequential_fire_nodes:B random_fire_nodes:B'),
        'WGEN': S('general', 'type:I weight:f value:I speed:f attack_oxygen:f barrel:F'),
        'WMEL': S('melee', 'attack_speed:B bash_damage:f reach:f stagger:I'),
        **KEYWORDS, **BOUNDS,
    },
    'DIAL': {'FULL': L('name'), 'PNAM': N('priority', 'f'), 'BNAM': F('branch'), 'QNAM': F('quest'),
             'KNAM': F('keyword'), 'DATA': S('data', 'flags:B category:B subtype:H'), 'SNAM': Z('subtype_code'),
             'TIFC': N('info_count', 'I')},
    'INFO': {
        'ENAM': S('response_flags', 'flags:H reset_hours:H'), 'DNAM': F('shared_info'), 'GNAM': F('info_group'),
        'TPIC': F('previous_topic'), 'RNAM': L('prompt'), 'ANAM': F('speaker'), 'TSCE': F('start_scene'),
        'PERK': F('skill_perk'), 'CTDA': C(), **CONDITION_TEXT,
        'TRDA': G('responses', 'TRDA', {
            'TRDA': S('data', 'emotion:F wem:I emotion_out:f'), 'NAM1': I('text'), 'NAM2': Z('script_notes'),
            'NAM3': Z('edits'), 'NAM4': Z('alternate_lip_text'), 'NAM9': Raw('text_hash'),
            'TROT': Raw('voice_overrides', many=True), 'TROI': F('original_info')}),
    },
    'PERK': {
        'FULL': L('name'), 'DESC': D('description'), 'TNAM': F('restriction'), 'UNAM': F('training'),
        'GNAM': Z('icon'), 'DATA': Field('data', _perk_data),
        'RNAM': F('bonus_perks', many=True),
        'PRRK': G('ranks', 'PRRK', end='PRRF', fields={
            'PRRK': None, 'PRRF': None, 'CTDA': C(), **CONDITION_TEXT, 'DESC': D('description'),
            'PRUC': N('upgrade_cost', 'I'), 'ATCP': None,
            'ATAN': G('activities', 'ATAN', end='ATAF', fields={
                'ATAN': Z('type'), 'FULL': L('name'), 'DESC': D('description'), 'DNAM': Z('arguments', many=True),
                'CTDA': C(), **CONDITION_TEXT, 'ANAM': Z('progression'), 'ATAV': Z('configuration'),
                'ATAF': None}),
            'PRKE': G('effects', 'PRKE', end='PRKF', fields={
                'PRKE': S('header', 'type:B rank:B priority:B'), 'PRKF': None, 'DATA': Field('data', _effect_data),
                'PRKC': N('condition_tab', 'b', many=True), 'CTDA': C(), **CONDITION_TEXT,
                'EPFT': Field('parameter_type', _parameter_type), 'EPFB': N('entry_id', 'H'), 'EPF2': L('button_label'),
                'EPF3': N('script_flags', 'H'),
                'EPFD': Field('parameter', _effect_parameter)})}),
    },
    'KYWD': {'FULL': L('name'), 'TNAM': N('keyword_type', 'I'), 'CNAM': S('color', 'r:B g:B b:B a:B'),
             'DNAM': Z('notes'), 'FLTR': Z('filter')},
    'FLST': {'FULL': L('name'), 'LNAM': F('forms', many=True)},
    'LVLI': LEVELED,
    'LVLN': LEVELED,
    'PKIN': {'CNAM': F('cell'), 'VNAM': N('version', 'I'), 'FNAM': N('flags', 'I'), 'FLTR': Z('filter'),
             'SNTP': F('snap_template'), **BOUNDS},
}


def _add(out, field, value):
    if field.many:
        out.setdefault(field.name, []).append(value)
    elif field.name not in out:
        out[field.name] = value
    else:                                   # a second one of a subrecord the schema holds single: keep both
        out.setdefault('_repeated', {}).setdefault(field.name, []).append(value)


def _decode(fields, subs, i, c, out, group=None):
    """Read subrecords from `i` into `out`, up to the end of `group`; returns where it stopped."""
    first, component = i, None
    while i < len(subs):
        sig, d = subs[i]
        if group and group.end is None and i > first and (sig == group.start or sig not in fields):
            return i
        f = fields.get(sig, False)
        if sig == 'BFCB':
            component = out.setdefault('_components', {}).setdefault(_z(d), {})
        if component is not None and f is False:
            if sig == 'BFCE':
                component = None
            elif sig != 'BFCB':
                component.setdefault(sig, []).append(d.hex())
            i += 1
            continue
        if isinstance(f, G):
            item = {}
            i = _decode(f.fields, subs, i, c, item, f)
            out.setdefault(f.name, []).append(item)
            continue
        if f:
            try:
                _add(out, f, f.read(d, c))
            except (struct.error, IndexError):
                out.setdefault('_other', {}).setdefault(sig, []).append(d.hex())
        elif f is False:
            out.setdefault('_other', {}).setdefault(sig, []).append(d.hex())
        i += 1
        if group and sig == group.end:
            break
    return i


def decode(sig, subs, c):
    """{field: value} of a record's subrecords. EDID is the caller's."""
    out = {}
    _decode(SCHEMA.get(sig, {'FULL': L('name')}), [x for x in subs if x[0] != 'EDID'], 0, c, out)
    return out
