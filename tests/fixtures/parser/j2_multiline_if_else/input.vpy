module top;
{% if True: %}
{%     for i in range(2): %}
wire a{{ i }};
{%     if i == 0:
        pass
    else: %}
wire b{{ i }};
{%     endif %}
wire c;
{% endif %}
endmodule
