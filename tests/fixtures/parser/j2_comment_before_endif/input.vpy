module top;
{% for i in range(2): %}
{%     if i == 0: %}
wire a;
{%     # the if ends here %}
{%     endif %}
wire b{{ i }};
