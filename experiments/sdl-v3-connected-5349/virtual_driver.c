/* Process-local SDL virtual joystick controls for the isolated replay. */
#define _POSIX_C_SOURCE 200809L
#include <SDL3/SDL.h>
#include <dlfcn.h>
#include <time.h>
#include <stdio.h>

struct control {
    SDL_JoystickID id;
    SDL_Joystick *joystick;
    Uint32 rumbles;
    Uint16 low;
    Uint16 high;
};

static struct control controls[4];

static bool SDLCALL report_motor(void *userdata, Uint16 low, Uint16 high)
{
    struct control *control = userdata;
    ++control->rumbles;
    control->low = low;
    control->high = high;
    return true;
}

const void *fixture_symbol(const char *name)
{
    return dlsym(RTLD_DEFAULT, name);
}

bool fixture_disable_hidapi(void)
{
    return SDL_SetHint(SDL_HINT_JOYSTICK_HIDAPI, "0");
}

bool fixture_sdl_events_active(void)
{
    return SDL_GamepadEventsEnabled() || SDL_JoystickEventsEnabled();
}

bool fixture_event_enabled(Uint32 event)
{
    return SDL_EventEnabled(event);
}

bool fixture_has_event(Uint32 event)
{
    return SDL_HasEvent(event);
}

bool fixture_remap(unsigned index)
{
    char guid[33];
    char mapping[256];
    SDL_GUIDToString(SDL_GetJoystickGUID(controls[index].joystick), guid, (int)sizeof(guid));
    snprintf(mapping, sizeof(mapping), "%s,Remapped fixture,a:b1,b:b0,", guid);
    return SDL_SetGamepadMapping(controls[index].id, mapping);
}

SDL_JoystickID fixture_attach(unsigned index)
{
    struct control *control = &controls[index];
    SDL_VirtualJoystickDesc desc;
    SDL_INIT_INTERFACE(&desc);
    desc.type = SDL_JOYSTICK_TYPE_GAMEPAD;
    desc.name = "Synthetic SDL3 gamepad";
    desc.naxes = SDL_GAMEPAD_AXIS_COUNT;
    desc.nbuttons = SDL_GAMEPAD_BUTTON_COUNT;
    desc.axis_mask = (1U << SDL_GAMEPAD_AXIS_COUNT) - 1U;
    desc.button_mask = (1U << SDL_GAMEPAD_BUTTON_COUNT) - 1U;
    desc.userdata = control;
    desc.Rumble = report_motor;
    *control = (struct control){0};
    control->id = SDL_AttachVirtualJoystick(&desc);
    if (control->id) {
        control->joystick = SDL_OpenJoystick(control->id);
        if (!control->joystick) {
            SDL_DetachVirtualJoystick(control->id);
            control->id = 0;
        }
    }
    return control->id;
}

bool fixture_detach(unsigned index)
{
    struct control *control = &controls[index];
    if (!control->id) {
        return false;
    }
    bool removed = SDL_DetachVirtualJoystick(control->id);
    SDL_CloseJoystick(control->joystick);
    control->id = 0;
    control->joystick = NULL;
    return removed;
}

void fixture_detach_all(void)
{
    for (unsigned i = 0; i < SDL_arraysize(controls); ++i) {
        if (controls[i].id) {
            fixture_detach(i);
        }
    }
}

bool fixture_button(unsigned index, unsigned button, bool down)
{
    return SDL_SetJoystickVirtualButton(controls[index].joystick, (int)button, down);
}

Uint64 fixture_motor(unsigned index)
{
    const struct control *control = &controls[index];
    return ((Uint64)control->rumbles << 32) | ((Uint64)control->low << 16) | control->high;
}

/* The measured test uses the ordinary SDL API. These wrappers are installed
 * in a separate untimed pass to verify the actual SDL call counts. */
static Uint64 calls[4];

void fixture_reset_counts(void)
{
    SDL_zeroa(calls);
}

Uint64 fixture_call_count(unsigned index)
{
    return calls[index];
}

SDL_JoystickID *fixture_count_get_gamepads(int *count)
{
    ++calls[0];
    return SDL_GetGamepads(count);
}

void fixture_count_update_gamepads(void)
{
    ++calls[1];
    SDL_UpdateGamepads();
}

bool fixture_count_gamepad_button(SDL_Gamepad *pad, int button)
{
    ++calls[2];
    return SDL_GetGamepadButton(pad, (SDL_GamepadButton)button);
}

Sint16 fixture_count_gamepad_axis(SDL_Gamepad *pad, int axis)
{
    ++calls[3];
    return SDL_GetGamepadAxis(pad, (SDL_GamepadAxis)axis);
}

Uint64 fixture_thread_cpu_ns(void)
{
    struct timespec time;
    if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &time) != 0) {
        return 0;
    }
    return (Uint64)time.tv_sec * 1000000000 + (Uint64)time.tv_nsec;
}
